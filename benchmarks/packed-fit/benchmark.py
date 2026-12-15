"""Time repeated all-pairs cosine for a preloaded, immutable control fit.

Isolated PR 53 experiment. Module patches require a single caller. It omits
the production delivery and evidence path. Compare each trial's last sweep to
the scalar reference as raw float64 words. Use one BLAS thread for all paths.
This is an assertion-based test harness, never a production authorization gate.
"""

import copy
import json
import mmap
import os
import random
import secrets
import select
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO
from itertools import combinations
from pathlib import Path
from statistics import median
from unittest.mock import patch

import numpy as np
import viper._entity_resolution as er
from bami.programs import load_gene_program_bank
from viper._entity_probe import Probe, ResolutionError
from viper._entity_resolution import EntitySource, EntityWorker
from viper._file_identity import file_observation, identify_path
from viper.artifact_values import FileObject
from viper.authoring import _freeze_output
from viper.outputs import EntitySpec, output
from viper.references import FileIdentity
from viper.roles import DataRole

if not __debug__:
    raise RuntimeError("This benchmark requires assertions")


RUN = "01M9T4BSFRVMK5YZMV0935DDT6"
FIT = FileIdentity(
    bytes=4863170,
    sha256="04a3cd33a7e4d409ed10d66f0ad3925ede0381767a97bf8a5aea0205673b5acf",
)


def prepare(rows):
    """Keep a private float64 header over immutable bytes."""
    x = np.ascontiguousarray(rows, dtype="<f8")
    return np.frombuffer(x.tobytes(), dtype="<f8").reshape(x.shape)


def cosine(a, b):
    """Compute the scalar reference on two nonzero saved rows."""
    x, y = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    return float(np.dot(x, y) / (np.linalg.norm(x) * np.linalg.norm(y)))


def batch(x, ij):
    """Use a batch of inner products and extract the upper triangle in order."""
    dots = np.matmul(x[:, None, None, :], x[None, :, :, None])[..., 0, 0]
    norms = np.sqrt(np.diag(dots))
    scale = norms[:, None] * norms[None, :]
    return np.divide(dots, scale, out=np.full_like(dots, np.nan), where=scale != 0)[ij]


if __name__ != "__main__":
    raise RuntimeError("Run this test as a standalone process")
base = Path.cwd()
lean_src = Path(__file__).with_name("PackedFit.lean").read_text(encoding="utf-8")
root = Path(os.environ.get("BAMI_ROOT", Path.home() / "projects/bami")).resolve()
raw = Path(
    os.environ.get("FIT_PATH", base.parent / "control_programs.npz")
).read_bytes()
assert FileIdentity.from_bytes(raw) == FIT
file = FileObject(FIT, lambda: BytesIO(raw))
entity = EntitySpec(
    bank_type="GeneProgramBank",
    value_type="GeneProgram",
    key_field="retained_cluster_ids",
    shared_field="gene_ids",
    row_field="programs",
)
spec = _freeze_output(
    root,
    f"experiments/bami_preparation/runs/baseline/{RUN}",
    "fit_control_programs",
    "control_programs",
    output(
        relative_path="control_programs.npz",
        data_role=DataRole.TRAIN,
        loader=load_gene_program_bank,
        entity=entity,
    ),
)
source = EntitySource(
    run=RUN,
    attempt=1,
    stage="fit_control_programs",
    output="control_programs",
    identity=FIT,
    declaration=spec,
)
expected = EntitySource.model_validate_json(source.model_dump_json())
with np.load(BytesIO(raw)) as a:
    ids = a["retained_cluster_ids"].tolist()
    genes = tuple(a["gene_ids"].tolist())
    w = a["programs"]
assert len(set(ids)) == 19 and w.shape == (19, 2000)
req = tuple((f"entry_{i}", k) for i, k in enumerate(ids))
pairs = list(combinations(ids, 2))
ij = np.triu_indices(len(ids), 1)
pos = {k: i for i, k in enumerate(ids)}
assert (pos[13], pos[15]) == (7, 8) and len(pairs) == 171
assert [(ids[i], ids[j]) for i, j in zip(*ij)] == pairs


def scalar(rows):
    return np.array([cosine(rows[pos[i]], rows[pos[j]]) for i, j in pairs])


ref = scalar(w)
assert (
    np.isfinite(ref).all()
    and abs(ref[pairs.index((13, 15))] - 0.8998083548180011) < 1e-12
)
refbytes = ref.tobytes()
print(
    sys.version.split()[0],
    np.__version__,
    FIT.sha256,
    "score",
    ref[pairs.index((13, 15))],
    flush=True,
)


paths = {"PR53": base / "review/lean/.lake/build/bin/probe"}
pins = {"PR53": "62eb465f79f3efd066802091d564ffc436b6696fd4cc491f635cda4c80900f48"}


class Timed(Probe):
    def check(self, s, r, o, mode="batch"):
        t = time.perf_counter_ns()
        super().check(s, r, o, mode)
        self.dt = (time.perf_counter_ns() - t) / 1e6
        self.frame = (s, r, o, mode)


probes = {}
for k, p in paths.items():
    ident = identify_path(p)[0]
    assert ident.sha256 == pins[k]
    probes[k] = Timed(p, ident)


def trial(p):
    t = time.perf_counter_ns()
    worker = EntityWorker(root, p)
    f = worker.collect(source, file, expected, req)
    out = batch(prepare([f(i).weights for i in ids]), ij)
    ms = (time.perf_counter_ns() - t) / 1e6
    assert out.tobytes() == refbytes and all(
        f(k).gene_ids == genes and f(k).weights.tobytes() == w[pos[k]].tobytes()
        for k in ids
    )
    return ms, p.dt, ms - p.dt


for p in probes.values():
    trial(p)

s, r, o, mode = probes["PR53"].frame


def u(x):
    assert type(x) is int and 0 <= x < 2**32
    return struct.pack("<I", x)


def label(x):
    assert type(x) is str and x
    z = x.encode("utf-8", "strict")
    return u(len(z)) + z


def labels(xs):
    if xs and all(type(x) is str and x.isascii() and len(x) == 15 for x in xs):
        sep = u(15)
        return u(len(xs)) + sep + sep.decode("ascii").join(xs).encode("ascii")
    return u(len(xs)) + b"".join(map(label, xs))


def header(s):
    return label(s[0]) + label(s[1]) + u(s[2]) + b"".join(map(label, s[3:]))


def encode(nonce, scope1, g, src_rows, scope2, want, scope3, axis, obs):
    return b"".join(
        [
            label(nonce),
            label("VIPER-PACK-1"),
            header(scope1),
            labels(g),
            u(len(src_rows)),
            *(u(k) + r for k, r in src_rows),
            header(scope2),
            u(len(want)),
            *(label(role) + u(k) for role, k in want),
            header(scope3),
            labels(axis),
            u(len(obs)),
            *(label(role) + u(k) + u(i) + r for role, k, i, r in obs),
        ]
    )


def wire(frame):
    a, b, c, _flag = frame
    sh, (g, rawrows) = json.loads(a)
    reqh, want = json.loads(b)
    obsh, obs = json.loads(c)

    def words(x):
        return np.array(x, dtype="<u4").tobytes()

    axis = obs[0][3][0]
    assert all(z[3][0] == axis for z in obs)
    return [
        secrets.token_hex(16),
        sh,
        g,
        [(k, words(r)) for k, r in rawrows],
        reqh,
        want,
        obsh,
        axis,
        [(role, k, i, words(r)) for role, k, i, (ax, r) in obs],
    ]


inp = wire(probes["PR53"].frame)
fresh = encode(*inp)
assert all(
    labels(ax) == u(len(ax)) + b"".join(map(label, ax))
    for ax in [genes, ("é", "a\x00b", "🧠"), ("x" * 15, "z" * 15)]
)
print("packed_len", len(fresh), flush=True)


@contextmanager
def native(src):
    tools = Path(
        os.environ.get("LEAN_BIN", base.parent / "tools/lean-4.28.0-linux/bin")
    )
    old = base / "review/lean/.lake/build"
    obj = [
        old / "ir" / (n + ".c.o.export")
        for n in (
            "Resolution",
            "Artifact/Core",
            "Artifact/Batch",
            "Artifact/Coverage",
            "Artifact/Keyed",
            "Profiles/ControlFit",
        )
    ]
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="vipertest-") as ram:
        env = {
            **os.environ,
            "LEAN_PATH": str(old / "lib/lean"),
            "TMPDIR": ram,
            "PATH": str(tools) + ":" + os.environ["PATH"],
        }
        path = Path(ram) / "test"
        out = subprocess.run(
            [tools / "lean", "--stdin", "-c", "/dev/stdout"],
            input=src.encode(),
            env=env,
            capture_output=True,
            check=False,
            timeout=60,
        )
        if (
            out.returncode
            or out.stderr
            or not out.stdout.startswith(b"// Lean compiler output")
        ):
            raise RuntimeError((out.stderr[:400], out.stdout[:450]))
        z = subprocess.run(
            [tools / "leanc", "-O3", "-o", path, *obj, "-x", "c", "-"],
            input=out.stdout,
            env=env,
            capture_output=True,
            check=False,
            timeout=70,
        )
        if z.returncode:
            raise RuntimeError(z.stderr[:900])
        print("native test ready", path.stat().st_size, flush=True)
        yield path


def call(path, msg, nonce, full=True, good=True):
    z = subprocess.run(
        [path] + (["--full"] if full else []),
        input=msg,
        capture_output=True,
        check=False,
        timeout=10,
    )
    assert (z.returncode, z.stdout, z.stderr) == (
        (0, b"ACCEPT " + nonce.encode() + b"\n", b"") if good else (1, b"", b"")
    ), (z.returncode, z.stdout, z.stderr[:250], good)


def vecbytes(row):
    assert type(row) is np.ndarray and row.dtype == np.dtype("<f4") and row.ndim == 1
    return row.tobytes()


def capture(slot):
    arr = slot.value.weights
    assert er._immutable(arr)
    return slot.role, slot.key, slot.row, (slot.value.gene_ids, vecbytes(arr))


def pack(scope, value):
    if type(value[0]) is list:
        g, rows = value
        assert all(len(r) == 4 * len(g) for k, r in rows)
        return (
            header(scope)
            + labels(g)
            + u(len(rows))
            + b"".join(u(k) + r for k, r in rows)
        )
    if len(value[0]) == 2:
        return (
            header(scope)
            + u(len(value))
            + b"".join(label(role) + u(k) for role, k in value)
        )
    axis = er._axis(value[0][-1][0])
    for role, k, i, (g, r) in value:
        if g is not axis and er._axis(g) != axis:
            raise ValueError("mixed axes")
        if len(r) != len(axis) * 4:
            raise ValueError("width")
    return (
        header(scope)
        + labels(axis)
        + u(len(value))
        + b"".join(label(role) + u(k) + u(i) + r for role, k, i, (g, r) in value)
    )


class Binary(Probe):
    def check(self, a, b, c, mode="batch"):
        start = time.perf_counter_ns()
        assert mode in ("full", "batch")
        nonce = secrets.token_hex(16)
        frame = label(nonce) + label("VIPER-PACK-1") + a + b + c
        assert file_observation(self._path.lstat()) == self._observed
        call(self._path, frame, nonce, mode == "full")
        self.dt = (time.perf_counter_ns() - start) / 1e6
        self.frame = frame


original_load = er.load_module


@contextmanager
def load_axis(*args, **kwargs):
    with original_load(*args, **kwargs) as modpair:
        module = modpair[0]
        check = module._validate_gene_ids
        seen = None

        def once(axis):
            nonlocal seen
            if seen is not None and axis is seen:
                return
            check(axis)
            if type(axis) is tuple and all(type(g) is str for g in axis):
                seen = axis

        module._validate_gene_ids = once
        yield modpair


@contextmanager
def codec():
    with patch.multiple(
        er, _words=vecbytes, _observe=capture, envelope=pack, load_module=load_axis
    ):
        yield


def compare(path, n=9):
    q = Binary(path, identify_path(path)[0])
    with codec():
        trial(q)
        assert fresh[36:] == q.frame[36:]
    values = {"json": [], "packed": []}
    for i in range(n):
        for which in list(values)[:: 1 if i % 2 else -1]:
            if which == "json":
                sample = trial(probes["PR53"])
            else:
                with codec():
                    sample = trial(q)
            values[which].append(sample)
    for key, val in values.items():
        print(
            key,
            "total,probe,other",
            [round(median(col), 4) for col in zip(*val)],
            "trial_ms",
            [round(s[0], 3) for s in val],
        )
    print(
        "speedup",
        median(x[0] for x in values["json"]) / median(x[0] for x in values["packed"]),
        flush=True,
    )


original_worker = EntityWorker


class ParallelWorker(original_worker):
    def _index(self, src, fo):
        if os.getpid() == self._pid and src in self._cache:
            return super()._index(src, fo)
        if os.getpid() != self._pid:
            raise ResolutionError("foreign process")
        raw = fo.read_bytes()
        if type(raw) != bytes or src.identity != fo.identity:
            raise ResolutionError("identity")
        digest = pool.submit(FileIdentity.from_bytes, raw)
        loader = src.declaration.loader
        spec = src.declaration.entity
        path = er.resolve_path(self._root, loader.path, operation="read")
        er.verify_artifact_loader_bytes(loader, path.read_bytes())
        for dep in spec.dependencies:
            identify_path(
                er.resolve_path(self._root, dep.path, operation="read"), expected=dep
            )
        with load_axis(path, root=self._root) as modpair:
            if digest.result() != src.identity:
                raise ResolutionError("wrong content")

            @contextmanager
            def preloaded(p, *, root):
                if p != path or root != self._root:
                    raise ResolutionError("loader mismatch")
                yield modpair

            with patch.object(er, "load_module", preloaded):
                idx, reusable = er._admit(self._root, self._owner, src, fo, raw)
        if reusable:
            self._cache[src] = idx
        return idx


def paired(path):
    global EntityWorker
    q = Session(path, identify_path(path)[0])
    q.start(True)
    try:
        samples = {k: [] for k in ("ordinary", "overlap", "loaded")}
        loader = source.declaration.loader
        file_path = er.resolve_path(root, loader.path, operation="read")
        er.verify_artifact_loader_bytes(loader, file_path.read_bytes())
        for dep in source.declaration.entity.dependencies:
            identify_path(
                er.resolve_path(root, dep.path, operation="read"), expected=dep
            )
        with load_axis(file_path, root=root) as pair:
            pass

        @contextmanager
        def loaded(p, *, root):
            if p != file_path:
                raise ResolutionError("path")
            yield pair

        with codec():
            for i in range(36):
                for key in random.Random(i).sample(list(samples), 3):
                    EntityWorker = (
                        ParallelWorker if key == "overlap" else original_worker
                    )
                    with patch.object(
                        er, "load_module", loaded if key == "loaded" else load_axis
                    ):
                        samples[key].append(trial(q))
            for key, vals in samples.items():
                print(
                    key,
                    "p25,50,95",
                    np.percentile(vals, [25, 50, 95], axis=0),
                    flush=True,
                )
            EntityWorker = ParallelWorker
            false_file = FileObject(
                FIT, lambda: BytesIO(raw[:-1] + bytes([raw[-1] ^ 1]))
            )
            try:
                EntityWorker(root, q).collect(source, false_file, expected, req)
            except ResolutionError as e:
                assert "wrong content" in str(e)
            else:
                raise AssertionError("failed SHA")
            print("altered file rejected", flush=True)
    finally:
        EntityWorker = original_worker
        q.close()


def selectiontest(path):
    q = Session(path, identify_path(path)[0])
    q.start(True)
    try:
        with codec():
            bank = original_worker(root, q).collect(source, file, expected, req)
    finally:
        q.close()
    plan = tuple(pairs)
    calls = 0

    def sweep(actual, assignment):
        nonlocal calls
        if (
            actual != expected
            or type(assignment) is not tuple
            or len(assignment) != len(plan)
        ):
            raise ResolutionError("foreign source or pair count")
        for pair in assignment:
            if (
                type(pair) is not tuple
                or len(pair) != 2
                or any(type(i) is not int for i in pair)
            ):
                raise ResolutionError("bad key type")
        if plan != assignment:
            raise ResolutionError("ordered plan mismatch")
        positions = {}
        rows = []
        left = []
        right = []
        for pair in assignment:
            if pair[0] == pair[1]:
                raise ResolutionError("self-pair")
            for key, target in zip(pair, (left, right)):
                if key not in positions:
                    v = bank(key)
                    if v is None:
                        raise ResolutionError("absent")
                    positions[key] = len(rows)
                    rows.append(v.weights)
                target.append(positions[key])
        x = prepare(rows)
        calls += 1
        return batch(x, (left, right))

    for a, b in [
        (source.model_copy(update={"attempt": source.attempt + 1}), plan),
        (source, plan[::-1]),
        (source, (plan[0][::-1],) + plan[1:]),
        (source, plan[:-1]),
        (source, (plan[1],) + plan[1:]),
        (source, ((ids[0], ids[0]),) + plan[1:]),
        (source, ((False, ids[1]),) + plan[1:]),
        (source, ((max(ids) + 1, ids[1]),) + plan[1:]),
    ]:
        try:
            sweep(a, b)
        except ResolutionError:
            pass
        else:
            raise AssertionError("bad selection")
    assert calls == 0
    testplan = tuple((i, j) for i, j in plan)
    times = []
    for _ in range(401):
        start = time.perf_counter_ns()
        scores = sweep(source, testplan)
        times.append((time.perf_counter_ns() - start) / 1e6)
        assert scores.tobytes() == refbytes
    print(
        "8 rejected with zero calls, 401 verified plan sweeps p50 p95",
        np.percentile(times, [50, 95]),
        flush=True,
    )


class Session(Binary):
    def start(self, shared):
        self.map = None
        args = [self._path, "--serve"]
        fds = ()
        if shared:
            fd = os.memfd_create("viper-fit")
            os.ftruncate(fd, 8388608)
            self.map = mmap.mmap(fd, 8388608)
            args = [self._path, "--shared", str(fd)]
            fds = (fd,)
        self.proc = subprocess.Popen(
            args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, pass_fds=fds
        )
        if shared:
            os.close(fd)
        assert self.reply() == b"READY\n"

    def reply(self):
        if not select.select([self.proc.stdout], [], [], 10)[0]:
            raise TimeoutError
        return self.proc.stdout.readline(80)

    def send(self, msg, full):
        h = u(len(msg)) + bytes([int(full)])
        if self.map is None:
            self.proc.stdin.write(h + msg)
        else:
            self.map[: len(msg)] = msg
            self.proc.stdin.write(h)
        self.proc.stdin.flush()
        return self.reply()

    def check(self, a, b, c, mode="batch"):
        t = time.perf_counter_ns()
        nonce = secrets.token_hex(16)
        msg = b"".join((label(nonce), label("VIPER-PACK-1"), a, b, c))
        assert (
            mode in ("batch", "full")
            and file_observation(self._path.lstat()) == self._observed
        )
        if self.send(msg, mode == "full") != b"ACCEPT " + nonce.encode() + b"\n":
            raise ResolutionError("session rejection")
        self.dt = (time.perf_counter_ns() - t) / 1e6

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(5)
        if self.map is not None:
            self.map.close()
        assert self.proc.returncode == 0


def sessiontest(path):
    print("session data, ms median and p95", flush=True)
    for shared in [False, True]:
        pin = identify_path(path)[0]
        startup = []
        for j in range(5):
            start = time.perf_counter_ns()
            q = Session(path, pin)
            q.start(shared)
            startup.append((time.perf_counter_ns() - start) / 1e6)
            if j < 4:
                q.close()
        print("shared", shared, "startup", np.percentile(startup, [50, 95]), flush=True)
        try:
            assert q.send(fresh, True) == b"ACCEPT " + inp[0].encode() + b"\n"
            assert q.send(fresh[:-1], True) == b"REJECT\n"
            assert q.send(fresh[:-1] + bytes([fresh[-1] ^ 1]), True) == b"REJECT\n"
            assert q.send(fresh + b"x", False) == b"REJECT\n"
            assert q.send(fresh, True) == b"ACCEPT " + inp[0].encode() + b"\n"
            with codec():
                measures = [trial(q) for _ in range(25)]
                print(
                    "initial fit total, checker, other",
                    np.percentile(measures, [50, 95], axis=0),
                    flush=True,
                )
                worker = EntityWorker(root, q)
                lookup = worker.collect(source, file, expected, req)
                assert lookup(max(ids) + 1) is None
                measures = []
                for i in range(51):
                    start = time.perf_counter_ns()
                    f = worker.collect(source, file, expected, req)
                    scores = batch(prepare([f(k).weights for k in ids]), ij)
                    measures.append([(time.perf_counter_ns() - start) / 1e6, q.dt])
                    assert scores.tobytes() == refbytes
                print(
                    "cached index, full recert total, checker",
                    np.percentile(measures, [50, 95], axis=0),
                    flush=True,
                )
        finally:
            q.close()


def negative(path):
    expected = 0
    for key in (
        "bit",
        "axis",
        "witness",
        "scope",
        "role",
        "order",
        "trailing",
        "truncate",
        "bad_utf",
        "missing",
        "duplicate",
        "bad_version",
        "bad_nonce",
        "short",
        "huge",
        "nonfinite",
        "sign",
        "wrongkey",
        "empty",
        "source_duplicate",
        "mismatched_label",
        "swapped",
    ):
        a = copy.deepcopy(inp)
        r, k, i, row = a[8][0]
        if key == "bit":
            a[8][0] = (r, k, i, bytes([row[0] ^ 1]) + row[1:])
        elif key == "axis":
            a[7].reverse()
        elif key == "witness":
            a[8][0] = (r, k, i + 1, row)
        elif key == "scope":
            a[6][2] += 1
        elif key == "role":
            a[5][0][0] = "unplanned"
        elif key == "order":
            a[8].reverse()
        elif key == "missing":
            a[8].pop()
            a[5].pop()
        elif key == "duplicate":
            a[2][0] = a[2][1]
            a[7][0] = a[7][1]
        elif key in ("nonfinite", "sign"):
            bits = u(0x7F800000 if key == "nonfinite" else 0)
            a[3][0] = (k, bits + row[4:])
            a[8][0] = (
                r,
                k,
                i,
                (bits if key == "nonfinite" else u(0x80000000)) + row[4:],
            )
        elif key == "wrongkey":
            a[8][0] = (r, k + 1, i, row)
        elif key == "empty":
            a[5] = []
            a[8] = []
        elif key == "source_duplicate":
            a[3][1] = a[3][0]
        elif key == "mismatched_label":
            a[7][0] = "Z"
        elif key == "swapped":
            a[8][0] = (r, k, i, a[8][1][-1])
        msg = encode(*a)
        if key == "trailing":
            msg += b"!"
        elif key == "truncate":
            msg = msg[:-1]
        elif key == "bad_utf":
            msg = msg.replace(a[2][0].encode(), b"\xff" + a[2][0].encode()[1:])
        elif key == "bad_version":
            msg = msg.replace(b"PACK-1", b"PACK-2")
        elif key == "bad_nonce":
            msg = msg[:4] + b"z" + msg[5:]
        elif key == "short":
            msg = b""
        elif key == "huge":
            msg = u(0xFFFFFFFF) + msg[4:]
        try:
            call(path, msg, a[0], good=False)
        except AssertionError:
            raise AssertionError(key)
        expected += 1
    call(path, fresh, inp[0], full=False)
    a = copy.deepcopy(inp)
    a[5] = a[5][:1]
    a[8] = a[8][:1]
    call(path, encode(*a), a[0], full=False)
    a[5].append(["alias", a[5][0][1]])
    a[8].append(("alias", *a[8][0][1:]))
    call(path, encode(*a), a[0], full=False)
    print("negative", expected, "batch modes 3 passed", flush=True)


def compare_decisions(path):
    """Check both executables against the same small fixtures and explicit verdicts."""
    from viper._entity_probe import envelope

    rng = random.Random(725)
    labels_ = ["α", "é", "e\u0301", "🧬", "z" * 15]
    for i in range(60):
        words = [0, 0x80000000, 1, 0x7F7FFFFF, rng.randrange(0x7F800000)]
        other = words.copy()
        keys = [7, 12]
        g = list(labels_)
        axis = list(g)
        src, req_scope, obs_scope = [list(inp[1]) for _ in range(3)]
        rows = [(keys[0], words), (keys[1], other)]
        req_ = [("a", 7), ("b", 12)]
        obs_ = [("a", 7, 0, (axis, words.copy())), ("b", 12, 1, (axis, other.copy()))]
        mode = i % 12
        full = mode != 1 and mode != 2
        if mode in (1, 2, 3):
            req_.pop()
            obs_.pop()
        if mode == 2:
            other[1] = 0x7FC00001
        if mode == 4:
            obs_[0][-1][1][0] = 0x80000000
        if mode == 5:
            axis.reverse()
        if mode == 6:
            obs_[1] = ("b", 12, 0, obs_[1][-1])
        if mode == 7:
            obs_scope[2] += 1
        if mode == 8:
            rows[1] = rows[0]
        if mode == 9:
            req_.reverse()
        if mode == 10:
            req_[1] = ("a", 12)
            obs_[1] = ("a", 12, 1, obs_[1][-1])
        if mode == 11:
            req_.append(("c", 7))
            obs_.append(("c", 7, 0, obs_[0][-1]))
        flag = "full" if full else "batch"
        fr = (
            envelope(src, (g, rows)),
            envelope(req_scope, req_),
            envelope(obs_scope, obs_),
            flag,
        )
        try:
            probes["PR53"].check(*fr)
            accepted = True
        except ResolutionError:
            accepted = False
        assert accepted == (mode in (0, 1, 11)), (i, accepted)
        packed = wire(fr)
        call(path, encode(*packed), packed[0], full=full, good=accepted)
    print("60 cross-checks passed, including 15 accepts and 45 rejections", flush=True)


with native(lean_src) as path:
    negative(path)
    compare(path, 16)
    sessiontest(path)
    selectiontest(path)
    assert encode(*inp) == fresh
    with ThreadPoolExecutor(max_workers=1) as pool:
        paired(path)

    compare_decisions(path)
