"""Exercise detached complete-group proofs against the production source scan."""

from dataclasses import replace
from typing import cast

import numpy as np
import pytest

from tests import _compiler as p
from tests import _sharing_cases
from tests._sharing_cases import CHECKER, call, pair, repeated
from tests.test_portable_gram import _bank
from tests.test_portable_projection import USES, _fixture
from viper import _portable_bank as bank
from viper import _portable_gram as gram
from viper import _portable_sharing as cs
from viper._portable_plan import Formula
from viper._portable_projection import BoundPin, Selection, project
from viper.evidence import VerificationError

_setup = _sharing_cases.sharing_environment


@pytest.mark.parametrize("tensor", [True, False])
def test_original_scan(tensor):
    """Preserve every original column, signed zero, subnormal and repeated use."""
    pin, raw = _fixture(CHECKER, tensor=tensor)
    bound = BoundPin(pin, CHECKER)
    qs = (
        (*USES, Selection(restart=0, keys=(13,)))
        if tensor
        else tuple(
            Selection(restart=0, keys=ks) for ks in [(4, 9), (9,), (4, 12), (4, 9)]
        )
    )
    root, give = bank.issue(bound, raw)
    expected = project(bound, raw, qs)
    assert give(qs) == give(tuple(reversed(qs)) * 2)
    assert bank.verify(pin, root, qs, give(qs)).to_bytes() == expected.to_bytes()
    assert bank.verify(pin, root, (), give(())).groups == ()
    if tensor:
        assert [x.column for x in expected.groups[0]] == [0, 2]
    else:
        q = (Selection(restart=0, keys=(9, 4)),)
        with pytest.raises(VerificationError):
            bank.verify(pin, root, q, give(q))


@pytest.mark.parametrize("fault", ["axis", "duplicate", "shape", "nan", "dtype"])
def test_reject_source(fault):
    """Reject malformed archives even when the offending row would stay hidden."""
    pin, raw = _fixture(CHECKER, tensor=fault != "duplicate", fault=fault)
    with pytest.raises(VerificationError, match="VR-MAP"):
        bank.issue(BoundPin(pin, CHECKER), raw)


def test_packet_integrity():
    """Flip every byte in turn, truncate at each boundary and swap authorities."""
    pin, raw = _fixture(CHECKER)
    root, give = bank.issue(BoundPin(pin, CHECKER), raw)
    qs = USES[:1]
    packet = give(qs)
    for i in range(len(packet)):
        for bad in (packet[:i], packet[:i] + bytes([packet[i] ^ 1]) + packet[i + 1 :]):
            with pytest.raises(VerificationError):
                bank.verify(pin, root, qs, bad)
    for bad in [
        packet + b"x",
        cast(bytes, bytearray(packet)),
        give(USES[1:2]),
        give((Selection(restart=0, keys=(13,)),)),
        packet[:16] + (1).to_bytes(8, "little") + packet[24:40] + packet[56:],
    ]:
        with pytest.raises(VerificationError):
            bank.verify(pin, root, qs, bad)
    other = pin.model_copy(update={"attempt": 2})
    foreign, disclose = bank.issue(BoundPin(other, CHECKER), raw)
    assert disclose(qs) == packet and foreign != root
    for identity, anchor in [(other, root), (pin, foreign), (pin, b"")]:
        with pytest.raises(VerificationError):
            bank.verify(identity, anchor, qs, packet)


def test_unknown_keys():
    """Reject nonexistent keys, missing restarts and ambiguous tensor selections."""
    pin, raw = _fixture(CHECKER)
    root, give = bank.issue(BoundPin(pin, CHECKER), raw)
    for r, ks in [
        (9, (13,)),
        (0, (99,)),
        (1, ()),
        (1, (13, 13)),
        (1, (13, 15)),
        (1, (1 << 90,)),
    ]:
        qs = (Selection(restart=r, keys=ks),)
        with pytest.raises(VerificationError):
            give(qs)
        with pytest.raises(VerificationError):
            bank.verify(pin, root, qs, give(USES[:1]))


def _siblings(mask):
    """Collapse only the deepest pairs, then count upwards on a perfect tree."""
    if not any(mask):
        return 1
    shallow = (1 << (len(mask) - 1).bit_length()) - len(mask)
    deep = mask[shallow:]
    total = sum(a != b for a, b in zip(deep[::2], deep[1::2], strict=True))
    mask = mask[:shallow] + [a or b for a, b in zip(deep[::2], deep[1::2], strict=True)]
    while len(mask) > 1:
        total += sum(a != b for a, b in zip(mask[::2], mask[1::2]))
        mask = [any(mask[i : i + 2]) for i in range(0, len(mask), 2)]
    return total


def test_all_subsets():
    """Independently count positions, rows and sibling digests on an uneven tree."""
    source = _bank(np.arange(18).reshape(9, 2), [(0, 1)]).calls[0]
    root, give = bank.issue(source.pin, source.artifact)
    for bits in range(512):
        mask = [bool(bits & 1 << j) for j in range(9)]
        chosen = [j for j in range(9) if mask[j]]
        qs = tuple(Selection(restart=0, keys=(j + 1,)) for j in chosen)
        packet = give(qs)
        size = len(chosen)
        assert len(packet) == (
            8 * size if size == 9 else 8 + size * 24 + 32 * _siblings(mask)
        )
        groups = bank.verify(source.pin.pin, root, qs, packet).groups
        assert [g[0].column for g in groups] == chosen
        assert [g[0].words for g in groups] == [
            tuple(np.array([2 * j, 2 * j + 1], dtype="<f4").view("<u4").tolist())
            for j in chosen
        ]


def _open(r):
    """Derive trusted calls separately from the transport for the test."""
    calls = []
    packets = []
    for c in r.calls:
        root, give = bank.issue(c.pin, c.artifact)
        calls.append(bank.Demand(c.ordinal, c.pin.pin, root, c.fields, c.bindings))
        packets.append(give(tuple(q for _, q in c.bindings)))
    return r.scope, tuple(calls), r.batches, tuple(packets)


def test_fresh_expression():
    """Reuse evidence across a changed formula, never its previous answer."""
    r = repeated()
    scope, calls, batches, packets = _open(r)
    c = calls[0]
    assert cs.evaluate_bank(scope, calls, batches, packets)[0][1] == 40
    assert gram.prepare_bank(scope, calls, batches, packets) is None
    new = Formula(
        name="scaled",
        expression=p.scale(
            p.Rational(numerator=3, denominator=1), c.fields[0].expression
        ),
    )
    result = cs.evaluate_bank(scope, (replace(c, fields=(new,)),), batches, packets)
    assert result[0][0].name == "scaled" and result[0][1] == 120
    for invalid in (
        replace(c, fields=c.fields * 2),
        replace(c, bindings=c.bindings[::-1]),
        replace(c, ordinal=True),
    ):
        with pytest.raises(VerificationError):
            cs.evaluate_bank(scope, (invalid,), batches, packets)


def test_exact_dispatch():
    """Check arbitrary dot order, repeated roots, multiple batches and late failure."""
    x = np.random.default_rng(241717).standard_normal((19, 2000)).astype("<f4")
    for r in [
        _bank(x, [(i, j) for i in range(19) for j in range(i)] + [(0, 1), (0, 1)]),
        pair(),
    ]:
        args = _open(r)
        new, old = gram.prepare_bank(*args), gram.prepare(r)
        assert new is not None and old is not None
        assert new.evaluate() == old.evaluate()
    scope, calls, batches, packets = args
    with pytest.raises(VerificationError, match="VR-MAP"):
        cs.evaluate_bank(
            scope,
            (replace(calls[0], ordinal=-1), calls[1]),
            batches,
            (packets[0], packets[1][:-1]),
        )


def test_dense_packet():
    """Reach raw payload size and reject a duplicate representation or changed bits."""
    x = np.array([[0.0, -0.0], [3.0, 1.0], [-1.0, 1.0]], dtype="<f4")
    c = _bank(x, [(2, 1), (0, 1)]).calls[0]
    root, give = bank.issue(c.pin, c.artifact)
    qs = tuple(q for _, q in c.bindings)
    packet = give(qs)
    assert packet == x.tobytes()
    assert bank.verify(c.pin.pin, root, qs, packet).to_bytes() == c.projection
    framed = len(x).to_bytes(8, "little") + b"".join(
        i.to_bytes(8, "little") + row.tobytes() for i, row in enumerate(x)
    )
    for bad in [
        framed,
        packet[:-1],
        packet + b"x",
        packet[:-1] + bytes([packet[-1] ^ 1]),
    ]:
        with pytest.raises(VerificationError):
            bank.verify(c.pin.pin, root, qs, bad)


def test_scrambled_storage():
    """Retain physical positions when the matrix label permutation is unknown."""
    c = call(
        2,
        [("s", p.dot(p.input("a", ("x", "y")), p.input("b", ("x", "y"))))],
        [("a", (5,)), ("b", (2,))],
        rows=((1, 2), (3, 4)),
        labels=(5, 2),
    )
    root, give = bank.issue(c.pin, c.artifact)
    qs = tuple(q for _, q in c.bindings)
    packet = give(qs)
    assert len(packet) == 40
    assert bank.verify(c.pin.pin, root, qs, packet).to_bytes() == c.projection
    with pytest.raises(VerificationError):
        bank.verify(c.pin.pin, root, qs, packet[-16:])


@pytest.mark.parametrize("n", [19, 128])
def test_minimum_uniform_cost(n):
    """Read each emitted proof size and match the uniform binary tree lower bound."""
    c = _bank(np.arange(2 * n).reshape(n, 2), [(0, 1)]).calls[0]
    root, give = bank.issue(c.pin, c.artifact)
    qs = tuple(Selection(restart=0, keys=(i + 1,)) for i in range(n))

    def hashes(batch):
        packet = give(batch)
        assert bank.verify(c.pin.pin, root, batch, packet).selection == batch
        if len(batch) == n:
            assert len(packet) == 8 * n
            return 0
        count, rem = divmod(len(packet) - 8 - 24 * len(batch), 32)
        assert rem == 0
        return count

    h = (n - 1).bit_length()
    counts = [hashes((q,)) for q in qs]
    assert max(counts) == h and sum(counts) == n * (h + 1) - 2**h
    assert sum(hashes(qs[:k]) for k in range(1, n + 1)) == {19: 37, 128: 448}[n]
