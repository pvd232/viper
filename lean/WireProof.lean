import Wire

/-!
# Reading a successful text verdict backward

Start at verified, which concerns the three original strings. Dispatch
identifies the source profile, then run_sound recovers the obligations
for the decoded batch. The proof concerns the parser's actual output.
Python must still associate each channel with the intended artifact,
request and observation.
-/

open Artifact
namespace Wire

private theorem bind_ok {α β : Type} {x : Except String α} {f : α → Except String β} {b : β} :
    (x >>= f) = .ok b ↔ ∃ a, x = .ok a ∧ f a = .ok b := by
  cases x <;> simp [bind, Except.bind]

variable {A K V W : Type} [DecidableEq K] {c : Checker A K V W} {a : A}
    {key : Read K} {value : Read V} {witness : Read W} {i : Input} {full : Bool} {d : Option (Domain (c.spec a))}

/-- A decoded batch satisfies the selected external relation. In complete mode,
    the exact lookup built from these observations also answers every key. -/
def Decoded {A K V W : Type} [DecidableEq K] (full : Bool)
    (expected : A → K → V → Prop) (c : Checker A K V W) (a : A)
    (key : Read K) (value : Read V) (witness : Read W) (i : Input) : Prop :=
    ∃ keys ps, many (pair label key) i.request.2 = .ok keys ∧
      many (observation key value witness) i.observed.2 = .ok ps ∧
      Checker.Bound i.source.1 i.request.1 i.observed.1 keys (ps.map Prod.fst) ∧
      (∀ x ∈ ps.map Prod.fst, expected a x.key x.value) ∧
      (full = true → ViperResolution.Contract (expected a) (Checker.collected ps)) ∧
      ∀ x w, (x,w) ∈ ps → c.hit a x.key x.value w = true

/-- Interpret the actual witnesses under an independently named relation. -/
theorem run_sound {expected : A → K → V → Prop} (impl : c.Implements expected)
    (ok : run c a key value witness i full d = .ok ()) :
    Decoded full expected c a key value witness i := by
  unfold run at ok
  obtain ⟨keys, h₁, h⟩ := bind_ok.mp ok
  obtain ⟨ps, h₂, h⟩ := bind_ok.mp h
  cases hb : c.batch a i.source.1 i.request.1 i.observed.1 keys ps <;> rw [hb] at h
  · contradiction
  have supported := (c.batch_iff _ _ _ _ _ _).mp ⟨ps, rfl, hb⟩
  refine ⟨keys, ps, h₁, h₂, supported.1, fun x hx => (impl a _ _).mp (supported.2 x hx),
    ?_, (c.batch_sound hb).2⟩
  intro required
  subst full
  cases d with
  | none => contradiction
  | some domain =>
    have cover : domain.covers ps = true := by
      cases hc : domain.covers ps
      · simp [hc] at h
      · rfl
    have checked := (Bool.and_eq_true_iff.mp hb).2
    have contract := (Checker.covers_iff_contract domain ps checked).mp cover
    exact fun k v => (contract k v).trans (impl a k v)

/-- Trace the original strings to the three actual envelopes. -/
theorem verify_sound {src req obs : String} (ok : verify full src req obs = .ok ()) :
    ∃ s q o, (parse src >>= envelope) = .ok s ∧
      (parse req >>= envelope) = .ok q ∧
      (parse obs >>= envelope) = .ok o ∧ dispatch full ⟨s,q,o⟩ = .ok () := by
  unfold verify at ok
  simp only [bind_ok] at ok ⊢
  obtain ⟨a,ha,s,hs,b,hb,q,hq,d,hd,o,ho,h⟩ := ok
  exact ⟨s,q,o,⟨a,ha,hs⟩,⟨b,hb,hq⟩,⟨d,hd,ho⟩,h⟩

/-- Dispatch pins a relation and decoder for each supported profile. -/
def Checked (full : Bool) (i : Input) : Prop :=
  match i.request.1.profile with
  | "text-table/v1" => ∃ shared rows table,
      pair Json.getStr? (many (pair Json.getStr? Json.getStr?)) i.source.2 = .ok (shared, rows) ∧
      Table.admit shared rows = some table ∧
      Decoded full Table.relates Table.checker table Json.getStr? (pair Json.getStr? Json.getStr?) Json.getNat? i
  | "byte-range/v1" => ∃ bytes, many byte i.source.2 = .ok bytes ∧
      Decoded full Window.relates Window.checker bytes (pair Json.getNat? Json.getNat?) (many byte) trivialWitness i
  | "control-fit/v1" => ∃ genes rows bank,
      pair (many Json.getStr?) (many (pair Json.getNat? (many Json.getNat?))) i.source.2 = .ok (genes, rows) ∧
      Profiles.ControlFit.admit genes rows = some bank ∧
      Decoded full Profiles.ControlFit.relates Profiles.ControlFit.checker bank Json.getNat? (pair (many Json.getStr?) (many Json.getNat?)) Json.getNat? i
  | _ => False

/-- Each profile admits the full source before checking any values. -/
theorem dispatch_sound (ok : dispatch full i = .ok ()) : Checked full i := by
  unfold dispatch at ok
  dsimp only at ok
  split at ok
  · rename_i profile
    rw [Checked, profile]
    obtain ⟨⟨s, rows⟩, hh, h⟩ := bind_ok.mp ok
    dsimp only at h
    split at h
    · rename_i tab ha
      exact ⟨s, rows, tab, hh, ha, run_sound (fun _ _ _ => Iff.rfl) h⟩
    · contradiction
  · rename_i profile
    rw [Checked, profile]
    obtain ⟨bytes, hh, h⟩ := bind_ok.mp ok
    exact ⟨bytes, hh, run_sound (fun _ _ _ => Iff.rfl) h⟩
  · rename_i profile
    rw [Checked, profile]
    obtain ⟨⟨genes, rows⟩, hh, h⟩ := bind_ok.mp ok
    dsimp only at h
    split at h
    · rename_i tab ha
      exact ⟨genes, rows, tab, hh, ha, run_sound (fun _ _ _ => Iff.rfl) h⟩
    · contradiction
  · contradiction

/-- A success of the pure executable implies all typed obligations. -/
theorem verified {src req obs : String} (ok : verify full src req obs = .ok ()) :
    ∃ s q o, (parse src >>= envelope) = .ok s ∧
      (parse req >>= envelope) = .ok q ∧
      (parse obs >>= envelope) = .ok o ∧ Checked full ⟨s,q,o⟩ := by
  obtain ⟨s,q,o,hs,hq,ho,h⟩ := verify_sound ok
  exact ⟨s,q,o,hs,hq,ho,dispatch_sound h⟩

end Wire
