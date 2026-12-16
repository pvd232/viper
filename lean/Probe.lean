import Portable
import WireProof
import MetricSignature
import Diagnostic
import FrameCodec

/-! Each frame owns its evidence. No checker state survives a verdict,
    even when a process handles several requests in the same worker. -/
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
  let [(role,k)] ← Wire.many (Wire.pair Wire.label Wire.Json.getNat?) want
    | throw "one request required"
  let [item] ← Wire.items seen | throw "one observation required"
  let [r,key,w,v] ← Wire.items item | throw "missing observation"
  unless (← Wire.label r) == role && (← key.getNat?) == k && v.isNull do throw "claim"
  let (ids,rows) ← Wire.pair (Wire.many Wire.Json.getStr?)
    (Wire.many (Wire.pair Wire.Json.getNat? (Wire.many Wire.Json.getNat?))) raw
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

/-- Check size and mode before allocating the body. -/
def header (h : ByteArray) : Option (Nat × UInt8) := do
  guard (h.size == 5)
  let count := PackedFit.getWord h 0
  guard (count ≤ 8388608 && h[4]! ≤ 5)
  return (count, h[4]!)

/-- One encoding per operation. Never retry rejected data in a different mode. -/
def dispatch (mode : UInt8) (body : ByteArray) : Option String := do
  match mode with
  | 0 => PackedFit.check body false
  | 1 => PackedFit.check body true
  | 2 => (check ["--signature"] (← String.fromUTF8? body)).toOption
  | 3 => (check ["--compare"] (← String.fromUTF8? body)).toOption
  | 4 => (check ["--absent"] (← String.fromUTF8? body)).toOption
  | 5 => Portable.verify body
  | _ => none

private def readExact (stream : IO.FS.Stream) (n : Nat) : IO ByteArray := do
  let mut bytes := ByteArray.emptyWithCapacity n
  while bytes.size < n do
    let part ← stream.read (n - bytes.size).toUSize
    if part.size == 0 then break
    bytes := bytes ++ part
  return bytes

/-- A clean EOF between requests is the only successful shutdown. Truncation
    or a failed check ends the session without an acceptance response. -/
def serve : IO UInt32 := do
  let sin ← IO.getStdin
  let sout ← IO.getStdout
  sout.putStr "READY\n"
  sout.flush
  repeat
    let h ← readExact sin 5
    if h.size == 0 then return 0
    let some (count, mode) := header h | return 2
    let body ← readExact sin count
    if body.size != count then return 2
    let some nonce := dispatch mode body | return 1
    sout.putStr s!"ACCEPT {nonce}\n"
    sout.flush
  return 0

open PackedFit PackedFit.Codec

/-- With an intact five-byte prefix the reader recovers the exact allowed
    body length and operation before touching any payload data. -/
theorem header_roundtrip (n : Nat) (op : UInt8) (hn : n ≤ 8388608) (ho : op ≤ 5) :
    header (put32 n ++ ⟨#[op]⟩) = some (n, op) := by
  have bound : n < 2^32 := by omega
  have word : getWord (put32 n ++ ⟨#[op]⟩) 0 = n := by
    simpa using in_word ByteArray.empty ⟨#[op]⟩ n bound
  have last : (put32 n ++ ⟨#[op]⟩)[4]! = op := by
    have h := at_byte (put32 n) ⟨#[op]⟩ ByteArray.empty 0 (by change 0 < 1; decide)
    simpa only [ByteArray.append_empty, put32_size, Nat.add_zero] using! h
  have one : (⟨#[op]⟩ : ByteArray).size = 1 := rfl
  unfold header
  rw [word, last]
  simp [ByteArray.size_append, put32_size, one, hn, ho, guard]

/-- The operation byte decides coverage. A scoped subset cannot serve as
    a complete lookup unless the full predicate also holds. -/
theorem dispatch_iff {nonce : String} {f : Frame} (h : Encodable nonce f) (full : Bool) :
    dispatch (if full then 1 else 0) (encode nonce f) = some nonce ↔ Exact f full := by
  cases full
  · exact check_encode h false
  · exact check_encode h true

/-- The numeric operation checks both words against the same original rows. -/
theorem portable_sound {b : ByteArray} {nonce : String}
    (ok : dispatch 5 b = some nonce) : Portable.Accepted b nonce :=
  Portable.sound ok

open Delivery Profiles.ControlFit

/-- Reuse the exact slots observed at admission. The source and observed
    slots must match the encoded input. The current signature and ordered
    binding still gate each new assignment. -/
theorem packed_entry_eq {X : Type} {nonce : String} {f : Frame}
    (p : Call Bank Nat (List String × List Nat) Nat Wire.Scope X)
    (slots : List (Slot Nat Nat X)) (picks : List (Call.Pick slots))
    (profile : p.checker = checker)
    (source : admit f.ids (f.rows.map (rowView f.ids.length)) = some p.source)
    (observed : p.observed slots = f.got.map (obsView f.axis))
    (h : Encodable nonce f) (full : Bool)
    (accepted : dispatch (if full then 1 else 0) (encode nonce f) = some nonce) :
    p.entryFromBank picks = p.entry (picks.map Call.project) := by
  apply p.entryFromBank_eq slots _ picks
  rw [profile, observed]
  obtain ⟨a, ha, batch, _⟩ := original f full
    ((checked_iff f full).mpr ((dispatch_iff h full).mp accepted))
  rw [source] at ha
  rw [Option.some.inj ha]
  exact (Bool.and_eq_true_iff.mp batch).2

end Probe

def main (args : List String) : IO UInt32 := do
  if args == ["--serve"] then return ← Probe.serve
  let some msg := String.fromUTF8? (← (← IO.getStdin).readBinToEnd) | return 1
  match Probe.check args msg with
  | .error _ => return 1
  | .ok nonce =>
    IO.println s!"ACCEPT {nonce}"
    return 0

#print axioms Probe.bound
#print axioms MetricSignature.checkAll_iff
#print axioms PackedFit.Codec.encoded_ER01
#print axioms Probe.header_roundtrip
#print axioms Probe.dispatch_iff
#print axioms Probe.packed_entry_eq
#print axioms Probe.portable_sound
#print axioms Portable.Exact.certifies
#print axioms Portable.certified_parity
#print axioms Portable.numerical_iff
#print axioms Portable.total
