import Lean
import Lean.Replay
import LeanExport.Parse
import ViperNat

/- Only trusted compiler modules are imported. Project declarations cross the
   boundary as data, stripped of initializers and compiler attributes. -/
open Lean

set_option Elab.async false
set_option compiler.postponeCompile false
set_option maxHeartbeats 8000000

private def readExport (path : String) : IO LeanExport.ExportedEnv :=
  IO.FS.withFile path .read fun handle => LeanExport.parseStream (.ofHandle handle)

-- Derive one adapter from the replayed type. The only dynamic expression
-- applied to an input is the named, kernel-checked definition.
private def adapter (entry : Name) (ty : Expr) : MetaM (Array String × Expr) := do
  Meta.withLocalDeclD `inputs (mkConst ``ViperInputs) fun inputs => do
    let mut args := #[]
    let mut body := mkConst entry
    let mut result := ty
    while let .forallE _ dom rest .default := result do
      if args.size ≥ 16 || rest.hasLooseBVars then throwError "invalid Lean parameters"
      let (tag, decoder) ←
        if dom == mkConst ``Nat then pure ("nat", ``viperNat)
        else if dom == mkConst ``Int then pure ("int", ``viperInt)
        else if dom == mkApp (mkConst ``List [.zero]) (mkConst ``Nat) then
          pure ("nats", ``viperNats)
        else if dom == mkApp (mkConst ``List [.zero]) (mkConst ``Int) then
          pure ("ints", ``viperInts)
        else throwError "unsupported Lean argument"
      body := mkApp body (mkApp2 (mkConst decoder) inputs (mkNatLit args.size))
      args := args.push tag
      result := rest
    if args.isEmpty then throwError "expected a function"
    if result == mkConst ``Nat then
      body := mkApp (mkConst ``Int.ofNat) body
    else unless result == mkConst ``Int do throwError "unsupported Lean result"
    return (args, ← Meta.mkLambdaFVars #[inputs] body)

private def serve (types : Array String) (fn : ViperInputs → Int) : IO Unit := do
  let input ← IO.getStdin
  let output ← IO.getStdout
  output.putStrLn ("ready " ++ String.intercalate "," types.toList)
  output.flush
  repeat
    let line ← input.getLine
    if line.isEmpty then break
    let [key, text] := line.trimAscii.toString.splitOn " " | throw (IO.userError "bad request")
    let .ok rows := Json.parse text >>= fromJson? (α := ViperInputs)
      | throw (IO.userError "invalid integer rows")
    unless rows.size == types.size do throw (IO.userError "invalid arity")
    let mut count := 0
    for row in rows, tag in types do
      count := count + row.length
      if count > 65536 || (!tag.endsWith "s" && row.length != 1) ||
          row.any (fun x => x.natAbs > 9007199254740991 || (tag.startsWith "nat" && x < 0)) then
        throw (IO.userError "invalid input domain")
    let value := fn rows
    if value.natAbs > 9007199254740991 then throw (IO.userError "outside exact integer range")
    output.putStrLn s!"{key} {value}"
    output.flush

private unsafe def prepare : MetaM (Array String × (ViperInputs → Int)) := do
  let entry := (← IO.FS.readFile "entry").toName
  let src ← readExport "Solution.ndjson"
  let trusted ← readExport "Init.ndjson"
  let base ← getEnv
  let additions := src.constMap.filter fun n _ => !base.contains n
  unless additions.contains entry && additions.size ≤ 256 do
    throwError "missing project entry or excessive declaration count"
  -- Every base dependency must match the canonical export of the approved
  -- primitive set. Reject every project axiom, opaque declaration and unsafe body.
  for (n, ci) in src.constMap do
    if base.contains n then
      unless trusted.constMap[n]? == some ci do
        throwError "outside trusted base: {n}"
    else
      unless entry.getPrefix.isPrefixOf n do throwError "out-of-scope declaration: {n}"
      match ci with
      | .defnInfo d => unless d.safety == .safe do throwError "unsafe definition"
      | .thmInfo _ => pure ()
      | _ => throwError "unsupported project declaration: {n}"
      for dep in ci.getUsedConstantsAsSet do
        unless src.constMap.contains dep do throwError "missing dependency: {dep}"
  let checked ← base.toKernelEnv.replay additions
  setEnv (Environment.ofKernelEnv checked)
  let some (.defnInfo d) := checked.find? entry | throwError "expected a definition"
  unless d.levelParams.isEmpty do throwError "unexpected universe parameters"
  let (types, expr) ← adapter entry d.type
  for n in src.constOrder do
    if let some ci := additions[n]? then
      unless checked.find? n == some ci do throwError "replay mismatch"
      if ci.isDefinition then Lean.compileDecls #[n]
  -- Check the complete application against one fixed host type before evaluation.
  let expected ← mkArrow (mkConst ``ViperInputs) (mkConst ``Int)
  Meta.check expr
  unless ← Meta.isDefEq (← Meta.inferType expr) expected do throwError "invalid adapter"
  return (types, ← Meta.evalExpr (ViperInputs → Int) expected expr)

unsafe def main : IO Unit := do
  initSearchPath (← findSysroot)
  let opts := Compiler.compiler.postponeCompile.set (Elab.async.set {} false) false
  enableInitializersExecution
  let env ← importModules #[{module := `ViperNat}] opts (loadExts := true)
  let ctx : Core.Context := {fileName := "Run.lean", fileMap := default, options := opts,
                             maxHeartbeats := 8000000000}
  let (fn, state, _) ← prepare.toIO ctx {env := env.setMainModule `EntryPoint}
  if state.messages.hasErrors then throw (IO.userError "compilation failed")
  serve fn.1 fn.2
