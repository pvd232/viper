"""Compare Lean stage decisions with the verified build, train and evaluate run."""

import json
from pathlib import Path

from tests.test_verification_acceptance import POLICY, build_complete_fixture
from viper import _subprocess as subprocess
from viper._verification.attempt import (
    verify_attempt_stages,
    verify_input_application,
    verify_producer_binding,
)
from viper._verification.plan import future_output
from viper.artifact_values import StageArtifactRef
from viper.evidence import VerificationError
from viper.inputs import ResolvedProducerInputRef
from viper.stages import ComputationResult
from viper.verification import verify_run_result

# Reference labels distinguish full receipts even when the payload digest agrees.
CASES = """
import StageProvenance
open StageProvenance
def done : List (Stage String) :=
  [⟨"build", "b", ["prior"]⟩, ⟨"train", "t", ["model", "resume_state"]⟩,
   ⟨"evaluate", "e", ["predictions"]⟩]
def plan := done.map Stage.name
def edge (consumer : Nat) := consumes done consumer "train" "model"
def calls (n : Nat) :=
  invocations (plan.map some) ((plan.take n).map Completion.executed)
#eval [order plan plan true && calls 3 plan,
       order plan ["build"] false && calls 1 ["build"], order plan ["build"] true,
       order plan ["build", "evaluate"] false, order plan ["build", "build"] false,
       edge 2 "t" "model" false, edge 1 "t" "model" false, edge 0 "t" "model" false,
       edge 2 "foreign" "model" false, edge 2 "t" "resume_state" false,
       edge 2 "t" "model" true, consumes done 2 "train" "absent" "t" "absent" false,
       calls 3 ["build", "evaluate"], calls 3 ["build", "evaluate", "train"],
       calls 3 (plan ++ ["evaluate"]), calls 1 ["build", "train"],
       calls 1 ["build", "evaluate"], calls 1 plan]
"""


def test_stage_provenance() -> None:
    """Check interrupted prefixes and exact future-input edges on both sides."""
    result, store, _ = build_complete_fixture()
    verified = verify_run_result(result, policy=POLICY, fetcher=store.fetch)
    plan, attempt = verified.plan, verified.attempts[0]
    build, train, evaluate = attempt.resolved_stages

    def order(
        indices: tuple[int, ...],
        complete: bool,
        receipts: tuple[int, ...] | None = None,
    ) -> bool:
        refs = tuple(attempt.resolved_stages[i] for i in indices)
        if receipts is None:
            receipts = tuple(range(len(refs)))
        candidate = attempt.model_copy(
            update={
                "resolved_stages": refs,
                "invocations": tuple(attempt.invocations[i] for i in receipts),
            }
        )
        try:
            verify_attempt_stages(
                candidate,
                plan.run,
                plan.stages,
                require_complete=complete,
                plan_reference=plan.reference,
                policy=POLICY,
                fetcher=store.fetch,
            )
        except VerificationError:
            return False
        return True

    stage = verified.resolved_stages[evaluate.stage_id]
    assert isinstance(stage, ComputationResult)
    model, test = stage.inputs["model"], stage.inputs["test"]
    assert isinstance(model, ResolvedProducerInputRef)
    assert isinstance(test, ResolvedProducerInputRef) and test.pointer is not None
    other = train.model_copy(update={"snapshot": build.snapshot})

    def edge(i: int, binding: ResolvedProducerInputRef, name: str = "model") -> bool:
        earlier = {r.stage_id: r for r in attempt.resolved_stages[:i]}
        declared = StageArtifactRef(stage_id="train", artifact_name=name)
        if future_output(declared, {k: plan.stages[k] for k in earlier}) is None:
            return False
        try:
            verify_input_application("model", declared, binding)
            verify_producer_binding(binding, earlier["train"], declared.artifact_name)
        except VerificationError:
            return False
        return True

    actual = [
        order((0, 1, 2), True),
        order((0,), False),
        order((0,), True),
        order((0, 2), False),
        order((0, 0), False),
        edge(2, model),
        edge(1, model),
        edge(0, model),
        edge(2, model.model_copy(update={"producer": other})),
        edge(2, model.model_copy(update={"name": "resume_state"})),
        edge(2, model.model_copy(update={"pointer": test.pointer})),
        edge(2, model.model_copy(update={"name": "absent"}), "absent"),
        # _verify_invocations requires all completed receipts in order.
        order((0, 1, 2), True, (0, 2)),
        order((0, 1, 2), True, (0, 2, 1)),
        order((0, 1, 2), True, (0, 1, 2, 2)),
        # Only the next in-flight computation may have an extra receipt.
        order((0,), False, (0, 1)),
        order((0,), False, (0, 2)),
        order((0,), False, (0, 1, 2)),
    ]
    assert [i for i, accepted in enumerate(actual) if accepted] == [0, 1, 5, 15]
    lean = Path(__file__).resolve().parents[1] / "lean"
    subprocess.run(["lake", "build", "StageProvenance"], cwd=lean, check=True)
    output = subprocess.run(
        ["lake", "env", "lean", "--stdin"],
        cwd=lean,
        input=CASES.encode(),
        capture_output=True,
        check=True,
    )
    assert json.loads(output.stdout) == actual
