"""Exercise real moment launches and retain both the clean and altered proposals."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
from dataclasses import asdict
from pathlib import Path

import numpy as np

from viper import _portable_columns as columns
from viper import _portable_screen as screen
from viper import _portable_tree as tree


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _case(name: str, binary: Path, variance: bool = False) -> dict:
    # Row 1 is a binary32 midpoint plus 2^-60. Its directed binary64 bounds
    # straddle the rounding decision, although binary64 alone loses the tail.
    h = 2.0**-12
    raw = np.array(
        [
            [1, 0, 0, 0],
            [1, h, 2.0**-30, 0],
            [1, h, 0, 0],
            [0, 0, 0, 0],
            [1, h, h, h],
            [2.0**-75, 2.0**-75, 0, 0],
        ],
        np.float32,
    )
    other = np.zeros_like(raw)
    if name.startswith("batch-"):
        rng = np.random.default_rng(1217)
        raw, other = rng.normal(size=(2, 129, 33)).astype(np.float32)
        # The first row of the second block needs refinement for distance.
        raw[-1] = other[-1] = 0
        raw[-1, :3] = [1, h, 2.0**-30]
    axis = tuple(map(str, range(raw.shape[1])))
    x = tree.VectorInput(binding="x", axis=axis)
    y = tree.VectorInput(binding="y", axis=axis)
    bindings = {"x": columns.Column(raw, axis=axis)}
    if variance:
        expr = tree.Reduce(op="populationVariance", source=tree.Coordinates(vector=x))
    else:
        bindings["y"] = columns.Column(other, axis=axis)
        expr = tree.Binary(op="squaredDistance", left=x, right=y)
    events: list[screen.Attempt] = []
    evidence: dict = {"case": name, "op": expr.op}

    def launch(packet: bytes) -> bytes:
        evidence["request_hex"] = packet.hex()
        r = subprocess.run(
            [binary.resolve()], input=packet, capture_output=True, timeout=75
        )
        evidence["status"] = r.returncode
        evidence["stderr"] = r.stderr.decode(errors="replace").strip()
        evidence["response_hex"] = r.stdout.hex()
        if r.returncode or r.stderr:
            raise RuntimeError(evidence["stderr"] or f"device exited {r.returncode}")
        if name == "false-bound":
            # Keep both endpoint casts correct and distinct while excluding
            # the true value. The checker must stop before any refinement.
            a = bytearray(r.stdout)
            n = len(raw)
            for p, fmt, v in [
                (24, "d", 0.0),
                (24 + 8 * n, "d", 0.5),
                (20 + 16 * n, "f", 0.0),
                (20 + 20 * n, "f", 0.5),
            ]:
                struct.pack_into("<" + fmt, a, p, v)
            evidence["altered_hex"] = a.hex()
            return bytes(a)
        return r.stdout

    policy = screen.Device(
        None if name == "miss" else launch, name != "forbidden", events.append
    )
    plan = columns.prepare(expr, bindings, "binary32", device=policy)
    expected = {
        "false-bound": "Lean rejected CUDA enclosure",
        "failed-launch": "invalid configuration argument",
        "forbidden": "unauthorized",
    }
    try:
        result = plan.run()
    except (RuntimeError, ArithmeticError) as fault:
        if name not in expected or expected[name] not in str(fault):
            raise
        if name == "failed-launch" and (
            evidence["status"] != 2 or evidence["response_hex"]
        ):
            raise AssertionError(
                "expected a CUDA launch error with no reply"
            ) from fault
        evidence["rejected"] = str(fault)
        if len(events) != 1 or events[0].path != "cuda-screen":
            raise AssertionError("fault triggered a second attempt") from fault
    else:
        if name in expected or not isinstance(result, np.ndarray):
            raise AssertionError("unexpected device release")
        exact = columns.prepare(expr, bindings, "exact").run()
        if not isinstance(exact, columns.Exact):
            raise AssertionError("missing exact reference")
        refs = exact.fractions()
        words = np.array(
            [columns._round32(q.numerator, q.denominator) for q in refs], np.float32
        )
        if words.tobytes() != result.tobytes():
            raise AssertionError("exact CPU reference disagrees")
        evidence["words"] = [f"{w:08x}" for w in result.view("<u4")]
        evidence["exact"] = [str(q) for q in refs]
        if name == "distance":
            if evidence["words"] != [
                "3f800000",
                "3f800001",
                "3f800000",
                "00000000",
                "3f800002",
                "00000001",
            ]:
                raise AssertionError("midpoint, ties or subnormal mismatch")
            if [(e.path, e.rows) for e in events] != [
                ("cuda-screen", tuple(range(len(raw)))),
                ("exact-cpu", (1,)),
            ]:
                raise AssertionError("expected exactly one authorized row retry")
        if name == "batch-distance" and [(e.path, e.rows) for e in events] != [
            ("cuda-screen", tuple(range(129))),
            ("exact-cpu", (128,)),
        ]:
            raise AssertionError("wrong retry index across a block boundary")
        if name == "miss" and [(e.path, e.rows) for e in events] != [
            ("exact-cpu", tuple(range(len(raw))))
        ]:
            raise AssertionError("capability miss must use only the exact host")
    if len({e.owner for e in events}) != 1:
        raise AssertionError("attempt owner changed")
    if name.startswith("batch-"):
        for key in ("request", "response"):
            data = bytes.fromhex(evidence.pop(key + "_hex"))
            evidence[key + "_sha256"] = hashlib.sha256(data).hexdigest()
        evidence["shape"] = raw.shape
        evidence["output_sha256"] = hashlib.sha256(
            b"".join(bytes.fromhex(w) for w in evidence.pop("words"))
        ).hexdigest()
        del evidence["exact"]
    evidence["attempts"] = [asdict(e) for e in events]
    return evidence


def main() -> None:
    """Verify authorization, rejection and batch order on the selected device."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kernel", type=Path)
    parser.add_argument("bad_launch", type=Path)
    args = parser.parse_args()
    cases = [
        _case(
            name,
            args.bad_launch if name == "failed-launch" else args.kernel,
            name.endswith("variance"),
        )
        for name in (
            "distance",
            "variance",
            "miss",
            "false-bound",
            "failed-launch",
            "forbidden",
            "batch-distance",
            "batch-variance",
        )
    ]
    ids = [e["execution"] for c in cases for e in c["attempts"]]
    if len(set(ids)) != len(ids) or len(
        {c["attempts"][0]["owner"] for c in cases}
    ) != len(cases):
        raise AssertionError("execution or owner reused")
    print(
        json.dumps(
            {
                "checker_sha256": _digest(screen._CHECKER),
                "source_sha256": _digest(
                    Path(screen.__file__).with_name("_portable_moments.cu")
                ),
                "cases": cases,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
