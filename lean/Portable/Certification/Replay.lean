import Portable.Certification.Sharing
import Portable.Output

namespace Portable.Certification.Sharing

open Portable.Exact Portable.Optimization Portable.Output

/-- If both workers return the same metric result, the checker accepts it
exactly when it matches the result computed from the original inputs. -/
theorem matching_results_iff
    (request : Request)
    (inputs : List Binding)
    (result : MetricResult) :

    verifyPair request inputs result result = true ↔
      canonical request inputs = some result := by

  -- Both workers returned the same value, so one comparison suffices.
  rw [verifyPair_iff, and_self]

  -- Check that value against the original metric and inputs.
  exact verify_iff request inputs result


/-- Extend cosine reuse to every admitted portable request. Once a result
passes verification, equality to it decides the numerical question. -/
theorem metric_result_reuse_iff
    (request : Request)
    (inputs : List Binding)
    (original candidate : MetricResult)
    (accepted : verify request inputs original = true) :
    verify request inputs candidate = true ↔ candidate = original := by

  constructor
  · intro candidateAccepted
    exact accepted_unique request inputs candidate original candidateAccepted accepted
  · intro sameResult
    rw [sameResult]
    exact accepted


/-- The owning run identifies the formula, original sources and both execution IDs.
The two traces include the worker roles and all ordered input occurrences. -/
structure PublishedMetric (Authorization Trace : Type) where
  authorization : Authorization
  measurementTrace : Trace
  verificationTrace : Trace
  measurement : MetricResult
  verification : MetricResult


/-- Read the result only when the supplied evidence matches the identity retained
at publication. The original input vectors are absent from this operation. -/
def loadVerified
    {Authorization Trace Identity : Type}
    [DecidableEq Identity]
    (identify : PublishedMetric Authorization Trace → Identity)
    (expected : Identity)
    (saved : PublishedMetric Authorization Trace) : Option MetricResult :=
  if identify saved = expected then
    some saved.measurement
  else
    none


/-- An integrity-checked load preserves the entire publication and its exact answer.

VIPER keeps the identity in a trusted run record. The binding premise applies
to this publication and the supplied record. It does not assert that a finite
digest is injective over all possible files. -/
theorem load_preserves_verified_result
    {Authorization Trace Identity : Type}
    [DecidableEq Identity]
    (request : Request)
    (inputs : List Binding)
    (identify : PublishedMetric Authorization Trace → Identity)
    (published saved : PublishedMetric Authorization Trace)
    (result : MetricResult)
    (verified : verifyPair request inputs
      published.measurement published.verification = true)
    (binding : identify saved = identify published → saved = published)
    (loaded : loadVerified identify (identify published) saved = some result) :
    saved = published ∧
    result = published.measurement ∧
    result = published.verification ∧
    canonical request inputs = some result := by

  -- The load checks the saved evidence against the owning run's identity.
  unfold loadVerified at loaded
  split at loaded
  next sameIdentity =>
    have sameRecord := binding sameIdentity
    subst saved
    have readResult := Option.some.inj loaded
    subst result

    -- Only publication needed the two original numerical checks.
    obtain ⟨first, second⟩ := (verifyPair_iff _ _ _ _).mp verified
    have agree := (metric_result_reuse_iff request inputs
      published.verification published.measurement second).mp first
    exact ⟨rfl, rfl, agree, (verify_iff _ _ _).mp first⟩

  next differentIdentity =>
    -- A mismatched identity returns none, so it cannot yield any result.
    contradiction


/-- Model one output slot in the owning run. A successful insert returns its
new identity. An occupied slot or a failed numerical check issues no identity. -/
def retainVerified
    {Authorization Trace Identity : Type}
    (request : Request)
    (inputs : List Binding)
    (identify : PublishedMetric Authorization Trace → Identity)
    (prior : Option Identity)
    (published : PublishedMetric Authorization Trace) : Option Identity :=
  match prior with
  | some _ => none
  | none =>
    if verifyPair request inputs published.measurement published.verification then
      some (identify published)
    else
      none


/-- A result loaded with a newly issued identity belongs to the first verified
publication for that output. Storage must preserve the run's lookup and bind
the presented bytes to that identity. No new numerical check occurs at load. -/
theorem retained_metric_reuse
    {Authorization Trace Identity : Type}
    [DecidableEq Identity]
    (request : Request)
    (inputs : List Binding)
    (identify : PublishedMetric Authorization Trace → Identity)
    (prior : Option Identity)
    (published saved : PublishedMetric Authorization Trace)
    (issued : Identity)
    (result : MetricResult)
    (retained : retainVerified request inputs identify prior published = some issued)
    (binding : identify saved = identify published → saved = published)
    (loaded : loadVerified identify issued saved = some result) :
    prior = none ∧
    issued = identify published ∧
    saved = published ∧
    result = published.measurement ∧
    result = published.verification ∧
    canonical request inputs = some result := by

  -- An occupied slot cannot return a second identity.
  cases prior with
  | some previous =>
    simp [retainVerified] at retained
  | none =>
    -- Recover the numerical check made at publication, then use its identity.
    by_cases checked :
        verifyPair request inputs published.measurement published.verification = true
    · have issuedIdentity : identify published = issued := by
        simpa [retainVerified, checked] using retained
      subst issued
      exact ⟨rfl, rfl, load_preserves_verified_result
        request inputs identify published saved result checked binding loaded⟩
    · simp [retainVerified, checked] at retained


open P

/-- VIPER assigns both identifiers before starting either calculation. -/
structure ReplayGrant where
  owner : String
  plan : String
  authorization : String
  measurement : String
  verification : String
  deriving DecidableEq


/-- Node numbers belong to one worker. The input to replay uses the worker's
first-visit ordering after checking that its numbering is a bijection. -/
structure WorkerGraph where
  purpose : String
  execution : String
  code : List (Instr Key)
  roots : Roots
  uses : List Record
  links : List Nat
  visits : List Nat


/-- Recover the vectors for numerical verification from the original role table.
Each member keeps its local position and its original binary32 bits. -/
def replayInputs (roles : Env) : List Binding :=
  roles.flatMap fun (name, positions, _, source, selection) =>
    (Projection.members source selection).zipIdx.map fun (member, index) =>
      let role := match positions with
        | none => InputRole.single name
        | some _ => InputRole.member name index
      ⟨role, source.axis, member.words⟩


/-- Resolve a role in the same table used by replayInputs. The graph audit
rejects every missing binding before its value can be consumed. -/
def replayOrigin (roles : Env) (name : String) : Origin :=
  match roles.lookup name with
  | some (_, pin, source, selection) =>
    ⟨pin, selection, Projection.members source selection⟩
  | none => ⟨"", ⟨0, []⟩, []⟩


/-- Reconstruct the expected fields from the authorized request. A worker
cannot supply its own output names, purpose or execution identity. -/
def replayFields
    (grant : ReplayGrant)
    (roles : Env)
    (request : Request)
    (purpose execution : String) : Fields :=
  request.zipIdx.map fun ((name, expression), index) =>
    let address : Address :=
      ⟨grant.owner, grant.plan, grant.authorization, purpose, execution,
        0, 0, "single", index, name⟩
    (address, lower (replayOrigin roles) expression)


/-- The resident CPU route computes each node once in dependency order. -/
def checkWorker
    (roles : Env)
    (expected : Fields)
    (purpose execution : String)
    (worker : WorkerGraph) : Bool :=
  decide (worker.purpose = purpose) &&
  decide (worker.execution = execution) &&
  decide (worker.visits = List.range worker.code.length) &&
  audit (fun _ => roles) expected worker.code worker.roots worker.uses worker.links


/-- A checked trace reconstructs each expression, preserves its ordered uses
and executes the same exact operations as its original tree. -/
def faithfulWorker
    (expected : Fields)
    (purpose execution : String)
    (worker : WorkerGraph) : Prop :=
  worker.purpose = purpose ∧
  worker.execution = execution ∧
  worker.visits = List.range worker.code.length ∧
  worker.uses = records expected ∧
  worker.roots.map Prod.fst = expected.map Prod.fst ∧
  references worker.code worker.roots expected = worker.links.map some ∧
  reconstruct worker.code worker.roots worker.uses = some (expected.map Prod.snd) ∧
  execute exactOps worker.code (worker.roots.map Prod.snd) =
    some (expected.map fun field => eval exactOps (erase field.2))


theorem checked_worker_faithful
    (roles : Env)
    (expected : Fields)
    (purpose execution : String)
    (worker : WorkerGraph)
    (checked : checkWorker roles expected purpose execution worker = true) :
    faithfulWorker expected purpose execution worker := by

  simp only [checkWorker, Bool.and_eq_true, decide_eq_true_eq] at checked
  obtain ⟨⟨⟨role, identity⟩, visits⟩, graph⟩ := checked

  -- Apply the existing reconstruction proof to this worker's own tables.
  obtain ⟨_, _, _, _, _, _, _, _, uses, roots, links, _, _, _, recover, values⟩ :=
    (expansion_preserves_request exactOps _ _ _ _ _ _).mp graph
  exact ⟨role, identity, visits, uses, roots, links, recover, values⟩


/-- Verify each account against the original grant, never against the other graph. -/
def checkReplay
    (grant : ReplayGrant)
    (roles : Env)
    (request : Request)
    (record : PublishedMetric ReplayGrant WorkerGraph) : Bool :=
  let first := replayFields grant roles request "measurement" grant.measurement
  let second := replayFields grant roles request "verification" grant.verification
  decide (record.authorization = grant) &&
  decide (grant.measurement ≠ grant.verification) &&
  checkWorker roles first "measurement" grant.measurement record.measurementTrace &&
  checkWorker roles second "verification" grant.verification record.verificationTrace &&
  verifyPair request (replayInputs roles) record.measurement record.verification


/-- Accepted resident CPU replay requires two distinct authorized executions.
Each reconstructs the requested fields and both give the canonical answer.
Process isolation and authentic storage are checked at their runtime boundaries. -/
theorem isolated_replay
    (grant : ReplayGrant)
    (roles : Env)
    (request : Request)
    (record : PublishedMetric ReplayGrant WorkerGraph)
    (accepted : checkReplay grant roles request record = true) :
    let first := replayFields grant roles request "measurement" grant.measurement
    let second := replayFields grant roles request "verification" grant.verification

    record.authorization = grant ∧
    record.measurementTrace.execution ≠ record.verificationTrace.execution ∧
    faithfulWorker first "measurement" grant.measurement record.measurementTrace ∧
    faithfulWorker second "verification" grant.verification record.verificationTrace ∧
    record.measurement = record.verification ∧
    canonical request (replayInputs roles) = some record.measurement := by

  intro first second
  simp only [checkReplay, Bool.and_eq_true, decide_eq_true_eq] at accepted
  obtain ⟨⟨⟨⟨owner, separate⟩, left⟩, right⟩, numerical⟩ := accepted

  have measurement := checked_worker_faithful roles first _ _ _ left
  have verification := checked_worker_faithful roles second _ _ _ right
  have distinct :
      record.measurementTrace.execution ≠ record.verificationTrace.execution := by
    rw [measurement.2.1, verification.2.1]
    exact separate

  -- Equality follows from the original numerical specification.
  obtain ⟨firstExact, secondExact⟩ := (verifyPair_iff _ _ _ _).mp numerical
  have sameAnswer := accepted_unique _ _ _ _ firstExact secondExact
  exact ⟨owner, distinct, measurement, verification, sameAnswer,
    (verify_iff _ _ _).mp firstExact⟩


end Portable.Certification.Sharing
