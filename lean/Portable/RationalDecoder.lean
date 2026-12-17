import Lean.Data.Json
import Portable.Rational

/-!
# Read a version-two scalar formula

The document contains only a formula. Supply independently authenticated
binary32 values to the evaluator. No result or expression can choose them.
-/

namespace Portable.Rational

open Lean (Json)

/-- Require precisely the keys that each branch will read. -/
private def size (obj : Json) (expected : Nat) : Except String Unit := do
  if (← obj.getObj?).size != expected then
    throw "unexpected scalar fields"

/-- An integer on this wire must have no fractional component. -/
private def integer (obj : Json) : Except String Int := do
  let .num number := obj | throw "expected integer"
  if number.exponent != 0 then throw "expected integer"
  return number.mantissa

/-- Reject nonpositive denominators and unreduced fractions before division. -/
private def fromParts (numerator denominator : Int) : Except String Rat :=
  if positive : 0 < denominator then
    if reduced : numerator.natAbs.Coprime denominator.toNat then
      .ok (Rat.mk' numerator denominator.toNat (by omega) reduced)
    else .error "unreduced fraction"
  else .error "nonpositive denominator"

/-- Reject alternate spellings instead of reducing a malformed wire value. -/
private def fraction (obj : Json) : Except String Rat := do
  size obj 2
  let numerator ← integer (← obj.getObjVal? "numerator")
  let denominator ← integer (← obj.getObjVal? "denominator")
  fromParts numerator denominator

/-- Reconstruct a typed tree. The depth budget bounds both children separately. -/
def readNode (depth : Nat) (obj : Json) : Except String Scalar := do
  match depth with
  | 0 => throw "scalar formula exceeds the depth limit"
  | remaining + 1 =>
      match ← (← obj.getObjVal? "op").getStr? with
      | "literal" =>
          size obj 2
          return .literal (← fraction (← obj.getObjVal? "value"))
      | "scalarInput" =>
          size obj 2
          let name ← (← obj.getObjVal? "binding").getStr?
          if name.isEmpty then throw "empty binding"
          return .scalarInput name
      | op =>
          let build ← match op with
            | "add" => pure Scalar.add
            | "sub" => pure Scalar.sub
            | "mul" => pure Scalar.mul
            | "div" => pure Scalar.div
            | _ => throw "unknown scalar operation"
          size obj 3
          let left ← readNode remaining (← obj.getObjVal? "left")
          let right ← readNode remaining (← obj.getObjVal? "right")
          return build left right

/-- Keep the existing v1 reader independent of the v2 scalar vocabulary. -/
def readScalar (obj : Json) (depth : Nat := 64) : Except String Scalar := do
  size obj 2
  if (← integer (← obj.getObjVal? "version")) != 2 then
    throw "expected scalar version 2"
  readNode depth (← obj.getObjVal? "expression")


/-- Only a nonempty name can refer to an external scalar.
Every node consumes one level of the caller's depth budget. -/
def fits : Nat → Scalar → Prop
  | 0, _ => False
  | _ + 1, .literal _ => True
  | _ + 1, .scalarInput name => name ≠ ""
  | n + 1, .add x y | n + 1, .sub x y
  | n + 1, .mul x y | n + 1, .div x y => fits n x ∧ fits n y

/-- Preserve the original left and right operands, including repeated uses. -/
private def binary (tag : String) (x y : Json) : Json :=
  Json.mkObj [("op", .str tag), ("left", x), ("right", y)]

/-- Write the reduced integers directly, without converting through a float. -/
private def ratio (q : Rat) : Json :=
  Json.mkObj [("numerator", q.num), ("denominator", q.den)]

/-- Serialize the original typed tree before any algebraic rewrites. -/
def encodeNode : Scalar → Json
  | .literal q => Json.mkObj [("op", .str "literal"), ("value", ratio q)]
  | .scalarInput name => Json.mkObj [("op", .str "scalarInput"), ("binding", .str name)]
  | .add x y => binary "add" (encodeNode x) (encodeNode y)
  | .sub x y => binary "sub" (encodeNode x) (encodeNode y)
  | .mul x y => binary "mul" (encodeNode x) (encodeNode y)
  | .div x y => binary "div" (encodeNode x) (encodeNode y)

/-- Attach version two at the formula boundary. -/
def encodeScalar (term : Scalar) : Json :=
  Json.mkObj [("version", 2), ("expression", encodeNode term)]

/-- A successful sequence has a witness for each successful read. -/
private theorem bind_ok {α β : Type} (first : Except String α)
    (next : α → Except String β) (result : β) :
    (first >>= next) = .ok result ↔
      ∃ a, first = .ok a ∧ next a = .ok result := by
  cases first with
  | error reason => simp [Bind.bind, Except.bind]
  | ok value => simp [Bind.bind, Except.bind]

private theorem pure_ok {α : Type} (x : α) :
    (pure x : Except String α) = .ok x := rfl

/-- Every Lean rational already satisfies both wire constraints. -/
private theorem read_ratio (q : Rat) : fraction (ratio q) = .ok q := by
  change fromParts q.num q.den = .ok q
  have positive : (0 : Int) < q.den := by exact_mod_cast q.den_pos
  rw [fromParts, dite_eq_left positive]
  simp only [Int.toNat_natCast]
  rw [dite_eq_left q.reduced]

/-- Decode the two operands with the same remaining depth budget. -/
private theorem read_pair
    (build : Scalar → Scalar → Scalar) (n : Nat) (x y : Scalar)
    (left : ∀ t, readNode n (encodeNode x) = .ok t ↔ fits n x ∧ x = t)
    (right : ∀ t, readNode n (encodeNode y) = .ok t ↔ fits n y ∧ y = t)
    (term : Scalar) :
    (do
      let a ← readNode n (encodeNode x)
      let b ← readNode n (encodeNode y)
      return build a b) = .ok term ↔
      (fits n x ∧ fits n y) ∧ build x y = term := by
  simp only [bind_ok, left, right, pure_ok, Except.ok.injEq]
  simp [and_assoc]

private theorem read_encoded (n : Nat) (original term : Scalar) :
    readNode n (encodeNode original) = .ok term ↔
      fits n original ∧ original = term := by
  induction n generalizing original term with
  | zero =>
      rw [readNode, fits]
      exact iff_of_false (by rintro ⟨⟩) (fun h => h.1)
  | succ n ih =>
      cases original with
      | literal q =>
          rw [readNode, encodeNode, fits]
          change (fraction (ratio q) >>= fun r => pure (Scalar.literal r)) =
            .ok term ↔ True ∧ _
          rw [read_ratio, true_and]
          exact ⟨Except.ok.inj, congrArg Except.ok⟩
      | scalarInput name =>
          rw [readNode, encodeNode, fits]
          change (do
            if name.isEmpty then throw "empty binding"
            return Scalar.scalarInput name : Except String Scalar) = .ok term ↔ _
          by_cases empty : name = ""
          · subst name
            exact iff_of_false (by rintro ⟨⟩) (fun h => h.1 rfl)
          · simp [String.isEmpty_iff, empty]
            exact ⟨Except.ok.inj, congrArg Except.ok⟩
      | add x y => exact read_pair Scalar.add n x y (ih x) (ih y) term
      | sub x y => exact read_pair Scalar.sub n x y (ih x) (ih y) term
      | mul x y => exact read_pair Scalar.mul n x y (ih x) (ih y) term
      | div x y => exact read_pair Scalar.div n x y (ih x) (ih y) term

/-- The decoder recovers exactly the original tree when it fits the wire policy. -/
theorem scalar_roundtrip (n : Nat) (original term : Scalar) :
    readScalar (encodeScalar original) n = .ok term ↔
      fits n original ∧ original = term := by
  exact read_encoded n original term

/-- Read the tag and require the exact number of keys for this constructor. -/
private def header (doc : Json) (tag : String) (arity : Nat) : Prop :=
  size doc arity = .ok () ∧ (doc.getObjVal? "op" >>= Json.getStr?) = .ok tag


/-- A literal must carry the exact two integers of its reduced rational. -/
def representsRatio (payload : Json) (q : Rat) : Prop :=
  size payload 2 = .ok () ∧
  (payload.getObjVal? "numerator" >>= integer) = .ok q.num ∧
  (payload.getObjVal? "denominator" >>= integer) = .ok (q.den : Int)

private theorem fraction_sound (payload : Json) (q : Rat)
    (ok : fraction payload = .ok q) : representsRatio payload q := by
  simp only [fraction, bind_ok] at ok
  obtain ⟨⟨⟩, count, a, top, num, numerator, b, bottom, den, denominator, checked⟩ := ok
  unfold fromParts at checked
  split at checked
  next positive =>
    split at checked
    · have same := Except.ok.inj checked
      subst q
      refine ⟨count, (bind_ok ..).mpr ⟨a, top, numerator⟩,
        (bind_ok ..).mpr ⟨b, bottom, ?_⟩⟩
      simpa [Int.toNat_of_nonneg (show 0 ≤ den by omega)] using denominator
    · cases checked
  · cases checked

/-- Describe the incoming tree by its fields, independently of traversal order. -/
def matchesNode : Scalar → Json → Prop
  | .literal q, doc =>
      header doc "literal" 2 ∧ representsRatio (doc.getObjValD "value") q
  | .scalarInput name, doc =>
      header doc "scalarInput" 2 ∧ name ≠ "" ∧
        (doc.getObjVal? "binding" >>= Json.getStr?) = .ok name
  | .add x y, doc =>
      header doc "add" 3 ∧ matchesNode x (doc.getObjValD "left") ∧
        matchesNode y (doc.getObjValD "right")
  | .sub x y, doc =>
      header doc "sub" 3 ∧ matchesNode x (doc.getObjValD "left") ∧
        matchesNode y (doc.getObjValD "right")
  | .mul x y, doc =>
      header doc "mul" 3 ∧ matchesNode x (doc.getObjValD "left") ∧
        matchesNode y (doc.getObjValD "right")
  | .div x y, doc =>
      header doc "div" 3 ∧ matchesNode x (doc.getObjValD "left") ∧
        matchesNode y (doc.getObjValD "right")

private theorem read_sound (n : Nat) (doc : Json) (term : Scalar)
    (ok : readNode n doc = .ok term) : matchesNode term doc ∧ fits n term := by
  induction n generalizing doc term with
  | zero =>
    rw [readNode] at ok
    cases ok
  | succ n ih =>
    rw [readNode, bind_ok] at ok
    obtain ⟨op, field, ok⟩ := ok
    rw [bind_ok] at ok
    obtain ⟨tag, string, ok⟩ := ok
    have htag : (doc.getObjVal? "op" >>= Json.getStr?) = .ok tag := by
      rw [field]
      exact string
    split at ok
    · -- A literal must use both original, reduced integers.
      simp only [bind_ok] at ok
      obtain ⟨⟨⟩, count, payload, raw, q, read, built⟩ := ok
      have same : Scalar.literal q = term := Except.ok.inj built
      subst term
      rw [matchesNode, Json.getObjValD, raw]
      exact ⟨⟨⟨count, htag⟩, fraction_sound payload q read⟩, trivial⟩
    · -- Reject an empty name before exposing the input constructor.
      simp only [bind_ok] at ok
      obtain ⟨⟨⟩, count, payload, raw, name, read, built⟩ := ok
      split at built
      · cases built
      next nonempty =>
        have valid : name ≠ "" := mt String.isEmpty_iff.mpr nonempty
        have same : Scalar.scalarInput name = term := Except.ok.inj built
        subst term
        exact ⟨⟨⟨count, htag⟩, valid, (bind_ok ..).mpr ⟨payload, raw, read⟩⟩, valid⟩
    · -- The four operations have the same shape. Their tags remain distinct.
      split at ok
      case h_5 => cases ok
      all_goals
        simp only [bind_ok, pure_ok, Except.ok.injEq] at ok
        obtain ⟨_, rfl, ⟨⟩, count, a, leftField, x, left,
          b, rightField, y, right, rfl⟩ := ok
        obtain ⟨first, firstFits⟩ := ih a x left
        obtain ⟨second, secondFits⟩ := ih b y right
        simp only [matchesNode, fits, Json.getObjValD, leftField, rightField]
        exact ⟨⟨⟨count, htag⟩, first, second⟩, firstFits, secondFits⟩

/-- Version, arity and original expression in the parsed JSON. -/
def describesScalar (doc : Json) (term : Scalar) : Prop :=
  size doc 2 = .ok () ∧ (doc.getObjVal? "version" >>= integer) = .ok 2 ∧
  matchesNode term (doc.getObjValD "expression")

/-- Every admitted v2 document has the specified version, shape and input names. -/
theorem scalar_sound (doc : Json) (depth : Nat) (term : Scalar)
    (accepted : readScalar doc depth = .ok term) :
    describesScalar doc term ∧ fits depth term := by
  simp only [readScalar, bind_ok] at accepted
  obtain ⟨⟨⟩, count, raw, version, number, decoded, rest⟩ := accepted
  split at rest
  · cases rest
  next correct =>
    have two : number = 2 := by simpa using correct
    subst number
    rw [bind_ok] at rest
    obtain ⟨expr, field, parsed⟩ := rest
    obtain ⟨matched, valid⟩ := read_sound depth expr term parsed
    refine ⟨⟨count, (bind_ok ..).mpr ⟨raw, version, decoded⟩, ?_⟩, valid⟩
    rw [Json.getObjValD, field]
    exact matched

end Portable.Rational
