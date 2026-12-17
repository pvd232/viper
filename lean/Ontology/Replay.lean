import Ontology.Wire
import Portable.Certification.Replay

/-! The application identity and exact numerical specification meet at a
single archived call. The registry supplies the trusted grant for that call. -/
namespace Ontology.Replay

open Portable.Certification.Sharing Portable.Output Portable.Exact
open Portable.Optimization
open Ontology.Wire

/-- A missing word denotes the checked zero-norm outcome for this profile. -/
def payload (words : Words) : MetricResult :=
  words.map fun (k, value) =>
    (k, match value with
    | none => Outcome.zeroNorm
    | some word => Outcome.binary64 word.toNat)

theorem ordered (words : Words) :
    (payload words).map Prod.fst = words.map Prod.fst := by
  simp [payload, Function.comp_def]

def decode (fields : MetricResult) : Words :=
  fields.map fun (k, value) =>
    (k, match value with
    | .zeroNorm => none
    | .binary64 n => some (BitVec.ofNat 64 n))

theorem recover_words (words : Words) : decode (payload words) = words := by
  induction words with
  | nil => rfl
  | cons head rest ih =>
    rcases head with ⟨name, _ | word⟩ <;>
      simp [payload, decode] at ih ⊢ <;> exact ih

theorem words_injective (x y : Words) : payload x = payload y ↔ x = y := by
  constructor
  · intro h
    simpa only [recover_words] using congrArg decode h
  · rintro rfl; rfl

abbrev Receipt := PublishedMetric ReplayGrant WorkerGraph
abbrev Bindings := Wire.ArtifactRef → Option ReplayGrant

/-- The caller pins the original position. The archive fixes its grant.
The existing replay checker verifies both traces on the original inputs. -/
def admit (issued : Bindings) (expected : Wire.ArtifactRef)
    (roles : P.Env) (request : Request) (record : Receipt)
    (result : Wire.Result Wire.ArtifactRef Words) : Prop :=
  result.producer = expected ∧ issued expected = some record.authorization ∧
  checkReplay record.authorization roles request record = true ∧
  payload result.fields = record.measurement

theorem pinned_replay (issued : Bindings) (expected : Wire.ArtifactRef)
    (roles : P.Env) (request : Request) (record : Receipt)
    (result : Wire.Result Wire.ArtifactRef Words)
    (accepted : admit issued expected roles request record result) :
    result.producer = expected ∧ issued result.producer = some record.authorization ∧
    record.measurementTrace.execution ≠ record.verificationTrace.execution ∧
    payload result.fields = record.verification ∧
    canonical request (replayInputs roles) = some (payload result.fields) := by
  obtain ⟨p, bound, replayed, same⟩ := accepted
  obtain ⟨_, separate, _, _, agree, exactResult⟩ :=
    isolated_replay record.authorization roles request record replayed
  exact ⟨p, p.symm ▸ bound, separate, same.trans agree, same.symm ▸ exactResult⟩

theorem unique_result (issued : Bindings) (expected : Wire.ArtifactRef)
    (roles : P.Env) (request : Request) (a b : Receipt)
    (x y : Wire.Result Wire.ArtifactRef Words)
    (first : admit issued expected roles request a x)
    (second : admit issued expected roles request b y) :
    x = y ∧ a.authorization = b.authorization := by
  obtain ⟨px, h₁, _, _, ex⟩ := pinned_replay _ _ _ _ _ _ first
  obtain ⟨py, h₂, _, _, ey⟩ := pinned_replay _ _ _ _ _ _ second
  have same := (words_injective x.fields y.fields).mp (Option.some.inj (ex.symm.trans ey))
  rw [px] at h₁
  rw [py] at h₂
  refine ⟨?_, Option.some.inj (h₁.symm.trans h₂)⟩
  cases x; cases y; simp_all

end Ontology.Replay
