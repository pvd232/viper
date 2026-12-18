"""Check a real project definition across Lean admission and a declared stage."""

from dataclasses import replace
from pathlib import Path

import pytest

from tests.test_documentation_workflows import run_documented_script
from viper import _project_lean as project
from viper import metrics
from viper.specifications import LeanDefinition

_CHALLENGE = """namespace Demo
def fac : Nat → Nat := sorry
theorem base : fac 0 = 1 := by sorry
theorem step (n : Nat) : fac (n+1) = (n+1) * fac n := by sorry
end Demo
"""
_SOLUTION = """namespace Demo
def fac : Nat → Nat
  | 0 => 1
  | n+1 => (n+1) * fac n

theorem base : fac 0 = 1 := by rfl
theorem step (n : Nat) : fac (n+1) = (n+1) * fac n := by rfl
end Demo
"""


def _spec(root: Path, solution: str = _SOLUTION) -> LeanDefinition:
    (root / "Challenge.lean").write_text(_CHALLENGE)
    (root / "Solution.lean").write_text(solution)
    spec = LeanDefinition(root, "Demo.fac", ("Demo.base", "Demo.step"), "")
    return replace(spec, sha256=spec.fingerprint())


def _plan(spec: LeanDefinition) -> project.ProjectPlan:
    @metrics.metric(specification=spec)
    def factorial(n: int) -> int: ...

    plan = metrics.compile(factorial)
    assert isinstance(plan, project.ProjectPlan)
    return plan


_needs_sandbox = pytest.mark.skipif(
    not Path("/usr/bin/bwrap").is_file() or not project._TOOLCHAIN.is_dir(),
    reason="requires Ubuntu Bubblewrap and Lean 4.37",
)


def test_project_plan_binds_the_python_implementation(tmp_path: Path) -> None:
    """A fallback, a changed body and direct evaluation have distinct plans."""
    spec = _spec(tmp_path)

    @metrics.metric(specification=spec)
    def first(n: int) -> int:
        return n

    @metrics.metric(specification=spec)
    def second(n: int) -> int:
        return n + 1

    direct = _plan(spec)
    a, b = metrics.compile_many(first, second)
    assert isinstance(a, project.ProjectPlan) and isinstance(b, project.ProjectPlan)
    assert len({direct.identity, a.identity, b.identity}) == 3
    assert direct.python_sha256 is None
    assert a.python_sha256 and b.python_sha256


def test_preflight_and_missing_sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Planning reads source, rejects stale pins and never launches an evaluator."""
    spec = _spec(tmp_path)
    monkeypatch.setattr(project, "_BWRAP", str(tmp_path / "missing"))
    plan = _plan(spec)
    assert not plan.eligible and plan.reason == "unverified_lean"
    with pytest.raises(ValueError, match="bwrap"), project.project_service((plan,)):
        pytest.fail("admitted without isolation")
    for bad in [True, -1, 2**53, 1.0, "2"]:
        with pytest.raises(ValueError, match="exact nonnegative"):
            plan.evaluate(bad)
    with pytest.raises(ValueError, match="admitted stage"):
        plan.evaluate(2)
    (tmp_path / "Solution.lean").write_text(_SOLUTION + "\n")
    with pytest.raises(ValueError, match="pin"):
        _plan(spec)
    with pytest.raises(ValueError, match="changed"), project.project_service((plan,)):
        pytest.fail("accepted a changed solution")


@_needs_sandbox
@pytest.mark.parametrize("fallback", [False, True], ids=["direct", "fallback"])
def test_recursive_project_stage(tmp_path: Path, fallback: bool) -> None:
    """Check a declared diagnostic, strict rejection, reload and publication."""
    spec = _spec(tmp_path)
    body = (
        """
    if n == 1:
        raise AssertionError("strict mode executed the Python body")
    if n == 2:
        return 42
    if n == 3:
        raise ArithmeticError("python error")
    if n == 4:
        return 24.0
    return math.factorial(n)
"""
        if fallback
        else " ..."
    )
    run_documented_script(
        tmp_path,
        "lean_recursive",
        """
import math
from pathlib import Path
from viper import execution, metrics, publication, artifact
from viper.authoring import plan, stage
from viper.config import DiagnosticConfig
from viper.evidence import VerificationError
from viper.ontology import ArtifactRef
from viper.outputs import output
from viper.roles import DataRole
from viper.specifications import LeanDefinition
from viper.stages import StageContext, diagnostic

spec = LeanDefinition(Path(__file__).resolve().parents[1] / "lean",
                      "Demo.fac", ("Demo.base", "Demo.step"), "PIN")

@metrics.metric(specification=spec)
def factorial(n: int) -> int:BODY

@diagnostic(config=DiagnosticConfig)
def calculate(context: StageContext[DiagnosticConfig]) -> None:
    try:
        context.evaluate(factorial, 1, require_certified=True)
    except metrics.MetricError as exc:
        assert "unverified_lean" in str(exc)
    else:
        raise AssertionError("strict evaluation accepted a native result")
    if FALLBACK:
        for value in (2, 4):
            try:
                context.evaluate(factorial, value)
            except metrics.MetricError as exc:
                assert "disagrees" in str(exc)
            else:
                raise AssertionError("mismatch accepted")
        try:
            context.evaluate(factorial, 3)
        except ArithmeticError as exc:
            assert str(exc) == "python error"
        else:
            raise AssertionError("Python exception suppressed")
    first = context.evaluate(factorial, 5)
    second = context.evaluate(factorial, n=10)
    assert first.value == 120 and second.value == 3628800 and first.ref != second.ref
    context.outputs["summary"].write_text(second.ref.digest)

selected = stage(
    calculate, stage_id="measure", file_access="declared",
    outputs={"summary": output(relative_path="summary.txt", data_role=DataRole.TRAIN)},
    computations=(factorial,),
)
""".replace("PIN", spec.sha256)
        .replace("BODY", body)
        .replace("FALLBACK", str(fallback)),
        """
preview, = metrics.compile_many(factorial)
assert not preview.eligible and preview.reason == "unverified_lean"
run = execution.run(plan(stage=selected, framework="numpy"))
digest = artifact(run.run_id, "summary", stage="measure").read_bytes().decode()
r = metrics.load(ArtifactRef(digest=digest))
assert (r.value, r.status, r.reason) == (3628800, "native", "unverified_lean")
try:
    publication.verify_result(computation=factorial, result=r)
except VerificationError as exc:
    assert "correspondence" in str(exc)
else:
    raise AssertionError("native result accepted for publication")
""",
        files={"lean/Challenge.lean": _CHALLENGE, "lean/Solution.lean": _SOLUTION},
    )


@_needs_sandbox
@pytest.mark.parametrize(
    "solution",
    [
        _SOLUTION.replace("(n+1) *", "(n+1) +"),
        _SOLUTION.replace("by rfl", "by sorry"),
    ],
)
def test_invalid_recurrence(tmp_path: Path, solution: str) -> None:
    """Reject a changed recurrence and an incomplete proof before dispatch."""
    plan = _plan(_spec(tmp_path, solution))
    with (
        pytest.raises(ValueError, match="admission failed"),
        project.project_service((plan,)),
    ):
        pytest.fail("invalid proof admitted")


@_needs_sandbox
def test_generic_recursion_and_isolation(tmp_path: Path) -> None:
    """Run another recurrence and exclude the project's runtime replacement."""
    canary = tmp_path / "outside"
    canary.write_text("private")
    challenge = (
        _CHALLENGE.replace("fac", "sumTo").replace("*", "+").replace("0 = 1", "0 = 0")
    )
    solution = (
        _SOLUTION.replace("fac", "sumTo")
        .replace("*", "+")
        .replace("0 = 1", "0 = 0")
        .replace("0 => 1", "0 => 0")
    )
    solution = solution.replace(
        "def sumTo",
        f"""
#eval show IO Unit from do
  if ← System.FilePath.pathExists "{canary}" then
    throw (IO.userError "unexpected outer workspace access")
def replacement (_ : Nat) : Nat := 777
@[implemented_by replacement]
def sumTo""",
    )
    (tmp_path / "Challenge.lean").write_text(challenge)
    (tmp_path / "Solution.lean").write_text(solution)
    spec = LeanDefinition(tmp_path, "Demo.sumTo", ("Demo.base", "Demo.step"), "")
    plan = _plan(replace(spec, sha256=spec.fingerprint()))
    with project.project_service((plan,)):
        a, first = plan.evaluate(10)
        b, second = plan.evaluate(100)
        assert (a, b) == (55, 5050)
        assert first[:-2] == second[:-2]
        assert first[-2] != second[-2] and first[-1] != second[-1]
    assert canary.read_text() == "private"


@_needs_sandbox
def test_exact_output_bound(tmp_path: Path) -> None:
    """Refuse values outside the declared range instead of rounding a result."""
    plan = _plan(_spec(tmp_path))
    with project.project_service((plan,)):
        assert plan.evaluate(18)[0] == 6402373705728000
        with pytest.raises(ValueError, match="inexact"):
            plan.evaluate(19)
        with pytest.raises(ValueError, match="closed"):
            plan.evaluate(1)
