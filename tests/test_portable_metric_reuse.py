"""Reuse one verified seven-field observation across two research questions."""

from pathlib import Path

import numpy as np
import pytest

from tests import test_portable_plan as examples
from tests.test_entity_resolution import _fit, _source
from viper import _portable_execution, _portable_run, diagnostics, portable
from viper._file_identity import identify_path
from viper.references import FileIdentity
from viper.storage import ArtifactStore

checker = examples.checker


def _comparison(checker: Path, path: Path) -> portable.Plan:
    """Build the four exact products from two basis vectors and two group means."""
    axis = ("x", "y")
    # All source entries are exact binary32 integers. Ten rows make each
    # decimal tenth exact until the seven final binary64 conversions.
    rows = [[1, 0], [0, 1], [8, 6], *([[0, 0]] * 9), [5, 9], *([[0, 0]] * 9)]
    keys = tuple(range(100, 100 + len(rows)))
    bank = _fit(keys=keys, words=np.array(rows, dtype="<f4").view("<u4"), genes=axis)
    path.write_bytes(bank.read_bytes())
    a = portable.input("a", axis)
    b = portable.input("b", axis)
    c = portable.mean("c", axis, tuple(range(2, 12)))
    d = portable.mean("d", axis, tuple(range(12, 22)))

    ac, bd = portable.dot(a, c), portable.dot(b, d)
    ad, bc = portable.dot(a, d), portable.dot(b, c)
    half = portable.Rational(numerator=1, denominator=2)
    same = portable.scale(half, portable.add(ac, bd))
    swapped = portable.scale(half, portable.add(ad, bc))
    return portable.plan(
        source=_source(bank),
        inventory=FileIdentity.from_bytes(b"seven-field example"),
        checker=identify_path(checker)[0],
        fields={
            "a_r_a_s": ac,
            "b_r_b_s": bd,
            "a_r_b_s": ad,
            "b_r_a_s": bc,
            "same": same,
            "swapped": swapped,
            "same_minus_swapped": portable.sub(same, swapped),
        },
        keys={"a": keys[0], "b": keys[1], "c": keys[2:12], "d": keys[12:]},
    )


def test_one_result_two_questions(
    tmp_path: Path, checker: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resolve two field selections from one artifact with all arithmetic disabled."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "viper.toml").touch()
    path = tmp_path / "bank.npz"
    plan = _comparison(checker, path)
    result_id = _portable_run.execute(plan, artifact=path, checker=checker)
    ref = portable.cite(result_id)
    path.unlink()

    def forbidden(*args, **kwargs):
        """Fail if either consumer starts a worker, an audit or an input lookup."""
        raise AssertionError("reading a verified field started another calculation")

    read = ArtifactStore.read
    opened = []

    def observe(store, reference, **options):
        """Record each artifact retrieved after publication."""
        opened.append(reference)
        return read(store, reference, **options)

    monkeypatch.setattr(ArtifactStore, "read", observe)
    monkeypatch.setattr(ArtifactStore, "resolve", forbidden)
    monkeypatch.setattr(diagnostics, "_worker_bytes", forbidden)
    monkeypatch.setattr(_portable_execution, "check_original", forbidden)
    monkeypatch.setattr(_portable_execution, "compute_verified", forbidden)

    # The separation question and the within-program similarity question
    # select different fields of the same observation.
    separation = portable.evidence(ref)
    similarity = portable.evidence(ref)
    assert isinstance(separation, portable.MetricEvidence)
    assert isinstance(similarity, portable.MetricEvidence)
    assert opened == [result_id, result_id]
    assert separation == similarity
    expected = [
        ("a_r_a_s", 0.80),
        ("b_r_b_s", 0.90),
        ("a_r_b_s", 0.50),
        ("b_r_a_s", 0.60),
        ("same", 0.85),
        ("swapped", 0.55),
        ("same_minus_swapped", 0.30),
    ]
    assert list(separation.fields.items()) == expected
    assert separation["same_minus_swapped"] == 0.30
    # Subtracting the two already rounded binary64 averages would give
    # 0.29999999999999993. The gap is itself an independently rounded field.
    assert (
        separation["same"] - separation["swapped"] != separation["same_minus_swapped"]
    )
    assert similarity["a_r_a_s"] == 0.80
    assert similarity["b_r_b_s"] == 0.90
    for index, (name, _) in enumerate(expected):
        selected = ref.select(name)
        assert selected.digest == ref.digest
        assert selected.selector == (name,)
        assert (
            tuple(separation.fields)[index] == tuple(similarity.fields)[index] == name
        )
        assert portable.value(selected) == separation[name]
