"""Differential checks for the signed product path in an isolated checkout."""

import json
import hashlib
from random import Random

from viper import _portable_energy as energy
from viper import _portable_gram as gram

rng = Random(987901)
assert energy._LIB is not None
h = hashlib.sha256()
native = fallback = count = 0

# Include empty layouts, vector tails and widths straddling 128 and 256.
for width in (0, 1, 2, 7, 8, 15, 23, 64, 127, 128, 129, 255, 256, 257, 2000):
    for bits in (0, 3, 28, 29, 30, 31, 35, 41, 53, 58, 62, 141):
        for factor in (False, True):
            # Cancel shared low bits independently in every column.
            shifts = [
                rng.randrange(min(bits, 28) + 1) if factor else 0 for _ in range(width)
            ]
            bank = tuple(
                tuple(
                    rng.randint(-((1 << (bits - d)) - 1), (1 << (bits - d)) - 1) << d
                    for d in shifts
                )
                for _ in range(5)
            )
            edges = tuple((i, j) for i in range(5) for j in range(5)) + (
                (1, 3),
                (3, 1),
                (1, 3),
            )
            want = tuple(
                sum(a * b for a, b in zip(bank[i], bank[j], strict=True))
                for i, j in edges
            )
            bind = energy.prepare_products(bank)
            if bind is None:
                fallback += 1
                out = tuple(gram.prepare_dots(bank)(edges))
            else:
                native += 1
                run = bind(edges)
                out = run()
                assert run() == out
            assert out == want, (width, bits, factor)
            count += len(edges)
            h.update(str(out).encode())
print(
    json.dumps(
        dict(native=native, fallback=fallback, products=count, sha256=h.hexdigest())
    )
)
