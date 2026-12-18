import LeanChecker

/-! Replay only the library modules selected by the build in tools/verify_lean.py.
LeanChecker already defines main. Use a process-local JSON list and #eval so the
toolchain's own replayFromImports checks all module parts and kernel declarations. -/
open Lean

namespace VerifyModules

private def targets : IO (Array Name) := do
  let some raw ← IO.getEnv "VIPER_REPLAY_MODULES"
    | throw <| IO.userError "missing VIPER_REPLAY_MODULES"
  let names ← IO.ofExcept (Json.parse raw >>= fromJson? (α := Array String))
  if names.isEmpty then throw <| IO.userError "empty replay inventory"
  let root := (← IO.FS.realPath (← IO.currentDir)) / ".lake" / "build" / "lib" / "lean"
  let mut seen : NameSet := {}
  let mut result := #[]
  for text in names do
    let m := text.toName
    if m.isAnonymous || (text.splitOn ".").any (·.isEmpty) ||
        text.contains '/' || text.contains '\\' then
      throw <| IO.userError s!"invalid module name '{text}'"
    if seen.contains m then throw <| IO.userError s!"duplicate replay target {m}"
    seen := seen.insert m
    let expected := modToFilePath root m "olean"
    if !(← expected.pathExists) then
      throw <| IO.userError s!"missing compiled module {m} at {expected}"
    let actual ← IO.FS.realPath (← findOLean m)
    if actual != expected then
      throw <| IO.userError s!"unexpected module path for {m}: {actual}, expected {expected}"
    result := result.push m
  return result

private unsafe def replay (m : Name) : IO Name := do
  try
    replayFromImports m
    return m
  catch e =>
    throw <| IO.userError s!"kernel replay failed for {m}: {e}"

private unsafe def run : IO Unit := do
  let modules ← targets
  let threads := (← IO.getEnv "LEAN_NUM_THREADS").bind String.toNat?
  let limit := max 1 (min 4 (threads.getD 4))
  let mut active : List (Task (Except IO.Error Name)) := []
  for m in modules do
    let t ← IO.asTask (replay m)
    if active.length + 1 >= limit then
      let (done, remaining) ← IO.waitAny' (t :: active)
      IO.println s!"replaying {← IO.ofExcept done}"
      active := remaining
    else
      active := t :: active
  for t in active do
    IO.println s!"replaying {← IO.ofExcept (← IO.wait t)}"

#eval run
end VerifyModules
