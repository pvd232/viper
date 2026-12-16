import Delivery
import Wire

/-! First diagnostic profile. One immutable source supplies homogeneous
positional arguments to a function returning a binary64 scalar. Python pins
the concrete class and observes the callable. This checker decides whether
its observed signature and ordered role assignment match the frozen plan. -/

namespace MetricSignature
open Artifact
open Wire (Json)

/-- These rules constrain ordered keys. None of them inspects the
function body or determines which arithmetic the callable performs. -/
inductive Rule where
  | anyKeys
  | distinct
  | increasing
  deriving DecidableEq

/-- The policy concerns entity identity. Different keys may have equal payloads. -/
def Permitted (rule : Rule) (keys : List Nat) : Prop :=
  match rule with
  | .anyKeys => True
  | .distinct => keys.Nodup
  | .increasing => keys.Pairwise (· < ·)

/-- A single decision procedure for all consumers of this profile. -/
def accepts (rule : Rule) (keys : List Nat) : Bool :=
  match rule with
  | .anyKeys => true
  | .distinct => decide keys.Nodup
  | .increasing => decide (keys.Pairwise (· < ·))

theorem accepts_iff (rule : Rule) (keys : List Nat) :
    accepts rule keys = true ↔ Permitted rule keys := by
  cases rule <;> simp [accepts, Permitted]

/-- Source-pinned type identity covers all required positional roles.
    The version tag fixes the scalar result and required calling convention. -/
structure Shape where
  names : List String
  positionalOnly : Nat
  valueType : String
  rule : Rule
  deriving DecidableEq

def Shape.signature (s : Shape) {V : Type} : Delivery.Signature Nat V where
  names := s.names
  joint xs := Permitted s.rule (xs.map Observation.key)
  test xs := accepts s.rule (xs.map Observation.key)
  correct _ := accepts_iff _ _

/-- Evaluate only metadata needed for eligibility, independently of payloads. -/
def eligible (s : Shape) (roles : List (String × Nat)) : Bool :=
  decide (roles.map Prod.fst = s.names) && accepts s.rule (roles.map Prod.snd)

/-- The executable condition coincides with the original delivery predicate
    for any value, witness and argument representation. -/
theorem eligible_iff {A V W P X : Type} (s : Shape)
    (p : Delivery.Call A Nat V W P X) (h : p.signature = s.signature)
    (xs : List (Observation Nat V)) :
    eligible s (xs.map (fun x => (x.role, x.key))) = true ↔ p.Eligible xs := by
  simp [eligible, Delivery.Call.Eligible, h, Shape.signature, accepts_iff, Function.comp_def]

def check (plan actual : Shape) (roles : List (String × Nat)) : Bool :=
  decide (actual = plan) && eligible plan roles

theorem check_iff (plan actual : Shape) (roles : List (String × Nat)) :
    check plan actual roles = true ↔
    actual = plan ∧ roles.map Prod.fst = plan.names ∧
    Permitted plan.rule (roles.map Prod.snd) := by
  simp [check, eligible, accepts_iff]

/-- With actual parameters pinned to this shape, the signature check and
    source batch together characterize entry of the original arguments.
    The runtime must observe the very slots supplied to this decision. -/
theorem authorization_iff {A V W P X : Type} [DecidableEq P]
    (plan actual : Shape) (p : Delivery.Call A Nat V W P X)
    (h : p.signature = plan.signature) (ss : List (Delivery.Slot Nat W X))
    (args : List X) :
    actual = plan ∧ p.entry ss = some args ↔
    check plan actual ((p.observed ss).map Prod.fst |>.map fun x => (x.role, x.key)) = true ∧
    p.checked (p.observed ss) = true ∧ args = ss.map Delivery.Slot.arg := by
  rw [p.entry_iff]
  simp only [check, Bool.and_eq_true, decide_eq_true_eq, eligible_iff plan p h]
  exact ⟨fun ⟨eq,ok,e,r⟩ => ⟨⟨eq,e⟩,ok,r⟩, fun ⟨⟨eq,e⟩,ok,r⟩ => ⟨eq,ok,e,r⟩⟩

private def decode (j : Json) : Except String Shape := do
  let [tag, ns, pos, ty, rule] ← Wire.items j | throw "signature shape"
  unless (← tag.getStr?) == "metric/float64/v1" do throw "signature version"
  let names ← Wire.many Wire.label ns
  let n ← pos.getNat?
  unless decide (names ≠ [] ∧ names.Nodup ∧ n ≤ names.length) do throw "signature roles"
  let r ← match ← rule.getStr? with
    | "allow_aliases" => pure Rule.anyKeys
    | "distinct_keys" => pure Rule.distinct
    | "increasing_keys" => pure Rule.increasing
    | _ => throw "signature rule"
  return ⟨names, n, ← Wire.label ty, r⟩

/-- Compare the observed function once, then check every ordered assignment
    before allowing the first metric call. -/
def checkAll (plan actual : Shape) (calls : List (List (String × Nat))) : Bool :=
  decide (calls ≠ [] ∧ actual = plan) && calls.all (eligible plan)

theorem checkAll_iff (plan actual : Shape) (calls : List (List (String × Nat))) :
    checkAll plan actual calls = true ↔
      calls ≠ [] ∧ actual = plan ∧ ∀ roles ∈ calls,
        roles.map Prod.fst = plan.names ∧ Permitted plan.rule (roles.map Prod.snd) := by
  have each (roles : List (String × Nat)) :
      eligible plan roles = true ↔ roles.map Prod.fst = plan.names ∧
        Permitted plan.rule (roles.map Prod.snd) := by
    simpa [check] using check_iff plan plan roles
  simp [checkAll, List.all_eq_true, each, and_assoc]

/-- Reject every malformed channel before returning an authorization. -/
def verify (plan actual roles : String) : Except String Unit := do
  let frozen ← decode (← Wire.parse plan)
  let observed ← decode (← Wire.parse actual)
  let calls ← Wire.many (Wire.many (Wire.pair Wire.label Json.getNat?)) (← Wire.parse roles)
  unless checkAll frozen observed calls do throw "signature mismatch"

end MetricSignature
