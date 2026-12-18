import Ontology.Wire

/-! A representation is sufficient for a set of queries when equality of its
codes implies equality of every answer. A minimal one also forgets everything
the queries cannot distinguish. This is relative to the specified observations. -/
namespace Ontology.Minimal

variable {S A B K : Type}

def Sufficient (observe : S → A) (code : S → B) : Prop :=
  ∀ x y, code x = code y → observe x = observe y

def Minimal (observe : S → A) (code : S → B) : Prop :=
  Sufficient observe code ∧ Sufficient code observe

def indistinguishable (observe : S → A) : Setoid S where
  r x y := observe x = observe y
  iseqv := ⟨fun _ => rfl, Eq.symm, Eq.trans⟩

def classify (observe : S → A) (x : S) : Quotient (indistinguishable observe) :=
  Quotient.mk _ x

theorem quotient_minimal (observe : S → A) :
    Minimal observe (classify observe) := by
  exact ⟨fun _ _ h => Quotient.exact h, fun _ _ h => Quotient.sound h⟩

/-- Every sufficient representation decodes to the same observable class.
Use the reachable image, so malformed or unissued codes need no default. -/
noncomputable def factor (observe : S → A) (code : S → B) (_enough : Sufficient observe code)
    (c : { b : B // ∃ x, code x = b }) : Quotient (indistinguishable observe) :=
  Quotient.mk _ (Classical.choose c.property)

theorem factor_correct (observe : S → A) (code : S → B)
    (enough : Sufficient observe code) (x : S) :
    factor observe code enough ⟨code x, x, rfl⟩ = classify observe x := by
  apply Quotient.sound
  apply enough
  exact Classical.choose_spec (show ∃ y, code y = code x from ⟨x, rfl⟩)

theorem cannot_merge (observe : S → A) (code : S → B) (h : Sufficient observe code)
    (x y : S) (different : observe x ≠ observe y) : code x ≠ code y :=
  fun same => different (h x y same)

/-- A wrapper whose extra fields are functions of its payload carries no
additional information. This includes selections and fixed operation tags. -/
theorem derived (f : A → B) : Minimal (fun a => (a, f a)) (id : A → A) := by
  constructor
  · intro a b h; exact congrArg (fun a => (a, f a)) h
  · intro a b h; exact congrArg Prod.fst h

/-- At an untyped boundary the role is observable. Two independent roles
with a common payload refute elimination of the discriminator. -/
theorem role_required (k l : K) (different : k ≠ l) (a : A) :
    ¬ Sufficient (id : K × A → K × A) Prod.snd :=
  fun h => different (congrArg Prod.fst (h (k,a) (l,a) rfl))

open Ontology.Wire

def citation (x : Wire.ArtifactRef) := (x.digest, x.selector)

theorem citation_minimal : Minimal (id : Wire.ArtifactRef → Wire.ArtifactRef) citation := by
  constructor
  · rintro ⟨d,s⟩ ⟨d',s'⟩ h; simpa [citation] using h
  · intro a b h; exact congrArg citation h

theorem owner_required : ¬ Sufficient citation Wire.ArtifactRef.selector := by
  intro h
  have e := congrArg Prod.fst (h ⟨0, []⟩ ⟨1, []⟩ rfl)
  exact (by decide : (0 : Digest) ≠ 1) e

theorem selector_required : ¬ Sufficient citation Wire.ArtifactRef.digest := by
  intro h
  have e := congrArg Prod.snd (h ⟨0, []⟩ ⟨0, [.position 0]⟩ rfl)
  cases e

def select (source : Wire.ArtifactRef) (name : String) : Wire.ArtifactRef :=
  ⟨source.digest, source.selector ++ [.name name]⟩

theorem group_address_derived (field : String) :
    Minimal (fun ref => (ref, select ref field)) (id : Wire.ArtifactRef → Wire.ArtifactRef) :=
  derived (fun ref => select ref field)

theorem result_minimal :
    Minimal (id : Wire.Result Wire.ArtifactRef A → Wire.Result Wire.ArtifactRef A) (fun r => (r.producer, r.fields)) := by
  constructor
  · rintro ⟨x,a⟩ ⟨y,b⟩ h; simpa using h
  · intro x y h; exact congrArg (fun r : Wire.Result Wire.ArtifactRef A => (r.producer,r.fields)) h

theorem producer_required (a : A) :
    ¬ Sufficient (id : Wire.Result Wire.ArtifactRef A → Wire.Result Wire.ArtifactRef A) Wire.Result.fields := by
  intro h
  have e := congrArg (fun r : Wire.Result Wire.ArtifactRef A => r.producer.selector)
    (h ⟨⟨0, []⟩, a⟩ ⟨⟨0, [.position 0]⟩, a⟩ rfl)
  cases e

theorem fields_required (a b : A) (diff : a ≠ b) :
    ¬ Sufficient (id : Wire.Result Wire.ArtifactRef A → Wire.Result Wire.ArtifactRef A) Wire.Result.producer := by
  intro h
  exact diff (congrArg Wire.Result.fields (h ⟨⟨0, []⟩, a⟩ ⟨⟨0, []⟩, b⟩ rfl))

/-- The call carries its operation. Equal arguments at different operations
may share an input representation and still dispatch differently. -/
theorem shared_input (op : K) (handler : K → A → B) :
    Minimal (fun x => (x, handler op x)) (id : A → A) :=
  derived (handler op)

/-- The issuer recovers each observation context from the call. A second
copy in every sealed result supplies no additional observation. -/
theorem registered_context (lookup : Wire.ArtifactRef → Wire.Recording)
    (publish : Wire.Recording → Wire.ArtifactRef)
    (correct : ∀ c, lookup (publish c) = c) :
    Minimal (id : Wire.Result Wire.Recording A → Wire.Result Wire.Recording A)
      (fun r => (publish r.producer, r.fields)) := by
  constructor
  · rintro ⟨p,x⟩ ⟨q,y⟩ h
    have hp : publish p = publish q := congrArg Prod.fst h
    have hx : x = y := congrArg Prod.snd h
    have he : p = q := by simpa only [correct] using congrArg lookup hp
    cases he
    cases hx
    rfl
  · intro x y h
    cases h
    rfl

/-- An authenticated verification retains a result reference, and the two
workers still have to agree on the invocation and satisfy the comparator. -/
theorem receipt_projection (read : Wire.ArtifactRef → Option A) (check : A → B → Bool)
    (ref : Wire.ArtifactRef) (row : A) (worker : B) (registered : read ref = some row) :
    ((read ref).map (fun r => check r worker)) = some (check row worker) := by
  rw [registered]
  rfl

/-- A field reference carries both the original occurrence and its name.
Recover both from equality of the selected paths, including repeated rows. -/
theorem selected_field_minimal :
    Minimal (id : Wire.ArtifactRef × String → Wire.ArtifactRef × String)
      (fun x => select x.1 x.2) := by
  constructor
  · rintro ⟨⟨d,s⟩,f⟩ ⟨⟨e,t⟩,g⟩ h
    have hd : d = e := congrArg Wire.ArtifactRef.digest h
    have hp := congrArg (fun r : Wire.ArtifactRef => r.selector.reverse) h
    simp [select] at hp
    rcases hp with ⟨rfl, hst⟩
    have hs : s = t := by simpa using congrArg List.reverse hst
    cases hd
    cases hs
    rfl
  · intro x y h
    cases h
    rfl

/-- The signature identifies the occurrences. The fixed reader supplies
the field values in that order, including failures on unknown references. -/
theorem signature_minimal (read : Wire.ArtifactRef → Option A) :
    Minimal (fun xs : List Wire.ArtifactRef => (xs, xs.map read)) id :=
  derived (List.map read)

/-- Across executions only the owner may change. Each occurrence preserves
its full selector. Equal resolutions at those owners suffice for every
ordered projection, including duplicates, omissions and missing outcomes. -/
def rebind (rename : Digest → Digest) (ref : Wire.ArtifactRef) : Wire.ArtifactRef :=
  { ref with digest := rename ref.digest }

theorem rebind_injective (rename : Digest → Digest)
    (distinct : ∀ a b, rename a = rename b → a = b)
    (x y : Wire.ArtifactRef) (h : rebind rename x = rebind rename y) : x = y := by
  rcases x with ⟨a,s⟩
  rcases y with ⟨b,t⟩
  have hd := distinct a b (congrArg Wire.ArtifactRef.digest h)
  have hp : s = t := congrArg Wire.ArtifactRef.selector h
  cases hd
  cases hp
  rfl

theorem projection_parity (before after : Wire.ArtifactRef → Option A)
    (rename : Digest → Digest) (refs : List Wire.ArtifactRef)
    (agree : ∀ r ∈ refs, before r = after (rebind rename r)) :
    refs.map before = (refs.map (rebind rename)).map after := by
  rw [List.map_map]
  exact List.map_congr_left agree

end Ontology.Minimal
