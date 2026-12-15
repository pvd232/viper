import WireProof
import MetricSignature
import Diagnostic

/-! A single-use pipe adapter for the design tests. No payload file can
    change between capture and the checker opening it. -/
namespace Probe

/-- Read exactly one four-line frame. The last newline must be followed by EOF. -/
def accept (msg : String) : Except String String := do
  let [nonce,src,req,obs,""] := msg.splitOn "\n" | throw "framing"
  unless nonce.length == 32 && nonce.toList.all (fun c =>
    c.isDigit || ('a' ≤ c && c ≤ 'f')) do throw "nonce"
  Wire.verify false src req obs
  return nonce

/-- Every positive reply belongs to the nonce and the three actual envelopes
    in this request, in ordinary batch mode. -/
theorem bound {msg nonce : String} (h : accept msg = .ok nonce) :
    ∃ src req obs, msg.splitOn "\n" = [nonce,src,req,obs,""] ∧
      Wire.verify false src req obs = .ok () := by
  unfold accept at h
  split at h
  · rename_i r src req obs eq
    by_cases valid : r.length == 32 && r.toList.all (fun c =>
      c.isDigit || ('a' ≤ c && c ≤ 'f'))
    · cases hv : Wire.verify false src req obs with
      | error e => simp [valid, hv] at h; contradiction
      | ok v =>
        cases v
        simp [valid, hv] at h
        have hn : r = nonce := Except.ok.inj h
        exact ⟨src,req,obs,hn ▸ eq,hv⟩
    · simp [valid] at h; contradiction
  · contradiction
/-- A miss is a single scoped query with an explicit null observation.
    The original table decides absence. No positive batch can consume it. -/
def absent (src req obs : String) : Except String Unit := do
  let (a,raw) ← Wire.envelope (← Wire.parse src)
  let (b,want) ← Wire.envelope (← Wire.parse req)
  let (c,seen) ← Wire.envelope (← Wire.parse obs)
  unless decide (a = b ∧ b = c) && a.profile == "control-fit/v1" do throw "scope"
  let [(role,k)] ← Wire.many (Wire.pair Wire.label Lean.Json.getNat?) want
    | throw "one request required"
  let [item] ← Wire.items seen | throw "one observation required"
  let [r,key,w,v] ← Wire.items item | throw "missing observation"
  unless (← Wire.label r) == role && (← key.getNat?) == k && v.isNull do throw "claim"
  let (ids,rows) ← Wire.pair (Wire.many Lean.Json.getStr?)
    (Wire.many (Wire.pair Lean.Json.getNat? (Wire.many Lean.Json.getNat?))) raw
  let some bank := Profiles.ControlFit.admit ids rows | throw "invalid source"
  unless Profiles.ControlFit.checker.check bank k none (← w.getNat?) do throw "present"

/-- Leave ordinary positive frames on the proved accept path. -/
def check (args : List String) (msg : String) : Except String String := do
  if args.isEmpty then return ← accept msg
  let [nonce,src,req,obs,""] := msg.splitOn "\n" | throw "framing"
  unless nonce.length == 32 && nonce.toList.all (fun c =>
    c.isDigit || ('a' ≤ c && c ≤ 'f')) do throw "nonce"
  match args with
  | ["--compare"] => Diagnostic.verify src req obs
  | ["--signature"] => MetricSignature.verify src req obs
  | ["--full"] => Wire.verify true src req obs
  | ["--absent"] => absent src req obs
  | _ => throw "mode"
  return nonce

end Probe

/-- A fresh child handles one frame and reports only the fixed verdict and nonce. -/
def main (args : List String) : IO UInt32 := do
  let some msg := String.fromUTF8? (← (← IO.getStdin).readBinToEnd) | return 1
  match Probe.check args msg with
  | .error _ => return 1
  | .ok nonce =>
    IO.println s!"ACCEPT {nonce}"
    return 0

#print axioms Probe.bound
