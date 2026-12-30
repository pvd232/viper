"""Exercise the installed wheel with no source checkout or build tools on PATH."""

import struct
from contextlib import chdir
from pathlib import Path
from tempfile import TemporaryDirectory

from viper import _portable_energy as energy
from viper import _portable_radix as radix
from viper import _portable_screen as screen
from viper import metrics
from viper._binaries import result_pair
from viper._portable_run import installed_checker
from viper.runtime import resolve_plan_policy


def training_mse(predictions, targets):
    """A small exact expression that must succeed without a developer checkout."""
    return ((predictions - targets) ** 2).mean()


def main() -> None:
    """Require both checkers, both acceleration libraries and independent replay."""
    native = Path(metrics.__file__).resolve().parent / "_native"
    assert installed_checker() == native / "verifyPortableOutput"
    assert screen.available()
    # Exercise the Lean export from the wheel without a local compiler or adapter.
    assert result_pair(
        2,
        2,
        3,
        producer_stage=True,
        consumer_stage=True,
        dependencies=False,
        array=True,
        specification=True,
    ) == (2, 3)
    for lib, name in ((energy._LIB, "energy"), (radix._LIB, "radix")):
        assert lib is not None and Path(lib._name) == native / f"{name}.so"
    # The squared distance between [1] and [0] is exactly binary32 1.0.
    screen._verify(
        struct.pack("<4sIIIffddIB", b"VSC2", 1, 1, 1, 1, 0, 1, 1, 0x3F800000, 1)
    )
    mode, settings = resolve_plan_policy(framework="numpy")
    assert (mode, settings.framework) == ("reproducible", "numpy")
    with TemporaryDirectory() as folder, chdir(folder):
        Path("viper.toml").touch()
        rows = metrics.select_rows(
            (struct.pack("<ff", 1, 3), struct.pack("<ff", 0, 0)),
            columns=("first", "second"),
            selections={"predictions": (0,), "targets": (1,)},
            source="wheel-smoke",
            shape="vector",
        )
        result = metrics.evaluate(training_mse, **rows)
        assert result.status == "certified" and result.exact("value") == 5
        assert metrics.audit(result.ref).fields.decision == "passed"
    print(
        "Installed wheel passed native loading, screening, exact evaluation and audit."
    )


if __name__ == "__main__":
    main()
