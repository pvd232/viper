import Lean.Data.Json
import Artifact
import Profiles.ControlFit

/-! Three independent inputs: decoded source, frozen request, observed evidence.
    JSON decoding, original ownership and file integrity are explicit trust boundaries.
    The positional wire format has no object fields whose duplicate names could collapse. -/
namespace Wire
open Lean Artifact

/-- Enforce wire conventions that JSON decoding itself loses.
    The normal parser still validates structure, escapes and hex digits. -/
private def tokens (quoted : Bool) : List Char → Bool
  | [] => !quoted
  | '"' :: tail => tokens (!quoted) tail
  | '\\' :: 'u' :: d :: h :: _ :: _ :: tail =>
    if d.toLower == 'd' && "89ab".contains h.toLower then
      match tail with
      | '\\' :: 'u' :: e :: l :: _ :: _ :: rest =>
        e.toLower == 'd' && "cdef".contains l.toLower && tokens quoted rest
      | _ => false
    else
      !(d.toLower == 'd' && "cdef".contains h.toLower) && tokens quoted tail
  | '\\' :: _ :: tail => tokens quoted tail
  | c :: tail => (quoted || c.isDigit || "[],nul \t\r\n".contains c) && tokens quoted tail

/-- Preflight the token spellings before JSON parsing discards them. -/
def parse (s : String) : Except String Json := do
  unless tokens false s.toList do throw "invalid scalar or unsigned integer token"
  Json.parse s

/-- Provenance asserted by each channel. Equality cannot authenticate a source. -/
structure Scope where
  /-- Versioned wire profile. -/
  profile : String
  /-- Original producer, before verified reuse. -/
  run : String
  /-- Original attempt number. -/
  attempt : Nat
  /-- Producing stage. -/
  stage : String
  /-- Named output. -/
  output : String
  /-- Lowercase SHA-256 of the original artifact bytes. -/
  digest : String
  /-- Frozen meaning of these bytes. -/
  interpretation : String
  deriving DecidableEq

/-- A total decoder with an explicit error path. -/
abbrev Read (T : Type) := Json → Except String T

/-- Require a JSON array before interpreting positions. -/
def items (j : Json) : Except String (List Json) := do
  return (← j.getArr?).toList

/-- Decode a sequence without coercing the element types. -/
def many {T : Type} (read : Read T) (j : Json) : Except String (List T) := do
  (← items j).mapM read

/-- Field pairs have exactly two members. -/
def pair {X Y : Type} (x : Read X) (y : Read Y) (j : Json) : Except String (X × Y) := do
  let [a,b] ← items j | throw "expected a pair"
  return (← x a, ← y b)

/-- Reject empty labels in roles and source identities. -/
def label (j : Json) : Except String String := do
  let s ← j.getStr?
  if s.isEmpty then throw "empty label"
  return s

/-- Each envelope carries a typed scope followed by its payload. -/
def envelope (j : Json) : Except String (Scope × Json) := do
  let [header, payload] ← items j | throw "expected [scope, payload]"
  let [p,r,n,s,o,d,i] ← items header | throw "invalid scope"
  let attempt ← n.getNat?
  if attempt = 0 then throw "attempt must be positive"
  let digest ← d.getStr?
  unless digest.length == 64 && digest.toList.all (fun c =>
      c.isDigit || ('a' ≤ c && c ≤ 'f')) do throw "invalid SHA-256"
  return (⟨← label p, ← label r, attempt, ← label s, ← label o, digest, ← label i⟩, payload)

/-- Documents remain separate until the proved batch operation compares them. -/
structure Input where
  /-- Pinned, independently decoded source. -/
  source : Scope × Json
  /-- Expected ordered roles from the plan. -/
  request : Scope × Json
  /-- Untrusted results with original witness positions. -/
  observed : Scope × Json

/-- Read the witness and value from one occurrence of a role. -/
def observation {K V W : Type} (key : Read K) (value : Read V) (witness : Read W) :
    Read (Observation K V × W) := fun entry => do
  let [r,k,w,v] ← items entry | throw "expected [role, key, witness, value]"
  let obs : Observation K V := ⟨← label r, ← key k, ← value v⟩
  return (obs, ← witness w)

/-- Check actual values against a typed source. Only positive results may be consumed. -/
def run {A K V W : Type} [DecidableEq K] (c : Checker A K V W) (a : A)
    (key : Read K) (value : Read V) (witness : Read W) (input : Input)
    (full : Bool) (domain : Option (Domain (c.spec a))) :
    Except String Unit := do
  let expected ← many (pair label key) input.request.2
  let pairs ← many (observation key value witness) input.observed.2
  unless c.batch a input.source.1 input.request.1 input.observed.1 expected pairs do
    throw "binding or value mismatch"
  if full then
    let some d := domain | throw "complete mode requires an enumerated domain"
    unless d.covers pairs do throw "incomplete source coverage"

/-- Byte windows admit exactly values in 0 through 255. -/
def byte (j : Json) : Except String Nat := do
  let b ← j.getNat?
  if b > 255 then throw "invalid byte"
  return b

/-- A window carries no auxiliary witness. -/
def trivialWitness (j : Json) : Except String Unit := do
  unless j.isNull do throw "expected null witness"

/-- Dispatch solely from the expected profile. Each schema admits its whole source. -/
def dispatch (full : Bool) (input : Input) : Except String Unit := do
  let raw := input.source.2
  match input.request.1.profile with
  | "text-table/v1" =>
    let (shared,rows) ← pair Json.getStr? (many (pair Json.getStr? Json.getStr?)) raw
    let some table := Table.admit shared rows | throw "duplicate source key"
    run Table.checker table Json.getStr? (pair Json.getStr? Json.getStr?) Json.getNat? input
      full (some table.domain)
  | "byte-range/v1" =>
    run Window.checker (← many byte raw) (pair Json.getNat? Json.getNat?) (many byte)
      trivialWitness input full none
  | "control-fit/v1" =>
    let words := many Json.getNat?
    let ids := many Json.getStr?
    let (genes,rows) ← pair ids (many (pair Json.getNat? words)) raw
    let some bank := Profiles.ControlFit.admit genes rows | throw "invalid control fit"
    run Profiles.ControlFit.checker bank Json.getNat? (pair ids words) Json.getNat? input
      full (some bank.val.domain)
  | _ => throw "unknown profile"

/-- Parse each envelope separately. Parsing failures stay separate from missing keys. -/
def verify (full : Bool) (src req observed : String) : Except String Unit := do
  dispatch full ⟨← envelope (← parse src), ← envelope (← parse req),
    ← envelope (← parse observed)⟩

end Wire
