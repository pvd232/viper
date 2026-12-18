import Portable.Certification.Rational
import Portable.Correctness
import Portable.Decoder
import Portable.RationalDecoder

/-! Keep the old request and result formats while extending scalar arithmetic. -/

namespace Portable.Certification.Rational

open Portable.Rational

/-- State v1 and v2 together. Each version keeps its own input representation.
The source and storage checks are separate from this language-level theorem. -/
theorem versioned_scalar_semantics :
    -- All seven v1 constructors keep their original decoder and exact meaning.
    (∀ text depth term, Decoder.decode text depth = .ok term →
      Decoder.Describes text term ∧
      ∀ inputs, Exact.evaluate term inputs = (do
        guard (inputs.map Exact.Binding.role).Nodup
        let rows ← inputs.mapM Exact.decodeBinding
        Exact.denote rows term)) ∧

    -- Existing saved v1 results must still be the ordered, canonical answers.
    (∀ request result depth job answers,
      Decoder.readJob request depth = .ok job →
      Decoder.readMetricResult result = .ok answers →
      Decoder.DescribesRequest request job.request ∧
      (Decoder.verify request result depth = .ok true ↔
        Output.canonical job.request job.inputs = some answers)) ∧

    -- Any v2 success must describe the supplied JSON, including its field names.
    (∀ doc depth term, readScalar doc depth = .ok term →
      describesScalar doc term ∧ fits depth term ∧
      ∀ inputs value, evaluate inputs term = some value ↔ denotes inputs term value) ∧

    -- A canonical v2 document succeeds exactly within both domains.
    (∀ term depth inputs value,
      (readScalar (encodeScalar term) depth).toOption.bind
        (evaluate inputs) = some value ↔
      fits depth term ∧ denotes inputs term value) := by
  refine ⟨?_, ?_, ?_, ?_⟩
  · intro text depth term decoded
    exact ⟨Decoder.decode_correct text depth term decoded, Exact.evaluate_correct term⟩
  · intro request result depth job answers parsed stored
    exact ⟨Decoder.readJob_correct request depth job parsed,
      Decoder.verify_iff request result depth job answers parsed stored⟩
  · intro doc depth term accepted
    obtain ⟨matchesDoc, valid⟩ := scalar_sound doc depth term accepted
    exact ⟨matchesDoc, valid, fun inputs => evaluate_iff inputs term⟩
  · intro term depth inputs value
    rw [Option.bind_eq_some_iff]
    have parsed (t : Scalar) :
        (readScalar (encodeScalar term) depth).toOption = some t ↔
          fits depth term ∧ term = t := by
      rw [← scalar_roundtrip]
      cases readScalar (encodeScalar term) depth <;> simp [Except.toOption]
    simp only [parsed, evaluate_iff]
    simp [and_assoc]

end Portable.Certification.Rational
