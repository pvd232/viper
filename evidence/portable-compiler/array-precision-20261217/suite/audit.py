"""Integer oracle for every output, with explicit ties to even."""

import math


def terms(case):
    """Derive one integer numerator and denominator per row."""
    raw = list(case.data.values())
    # Use an exact common exponent determined from each fixture, independent of VIPER.
    if case.dtype.kind == "f":
        vs = [a.ravel().tolist() for a in raw]
        e = max(t.as_integer_ratio()[1].bit_length() - 1 for arr in vs for t in arr)
        scale = 1 << e
        arrays = [
            [(lambda nd: nd[0] * (scale // nd[1]))(v.as_integer_ratio()) for v in arr]
            for arr in vs
        ]
    else:
        scale = case.scale
        arrays = [a.ravel().tolist() for a in raw]
    a = arrays[0]
    k = case.name
    for j in range(case.n):
        if raw[0].ndim == 2:
            w = raw[0].shape[1]
            x = a[j * w : (j + 1) * w]
            if k == "mean":
                yield sum(x), scale * w
            elif k == "sum":
                yield sum(x), scale
            elif k == "count":
                yield w, 1
            elif k == "coordinate":
                yield x[w // 2], scale
            elif k == "product8":
                yield math.prod(x), scale**w
            elif k == "variance":
                yield w * sum(v * v for v in x) - sum(x) ** 2, (scale * w) ** 2
            else:
                y = arrays[1][j * w : (j + 1) * w]
                if k in ("dot", "dot_scaled"):
                    yield sum(v * u for v, u in zip(x, y, strict=True)), scale**2
                elif k == "distance":
                    yield sum((v - u) ** 2 for v, u in zip(x, y, strict=True)), scale**2
                else:
                    raise ValueError(k)
        else:
            x = a[j]
            y = arrays[1][j] if len(arrays) > 1 else None
            z = arrays[2][j] if len(arrays) > 2 else None
            if k in ("add", "add_scaled"):
                yield x + y, scale
            elif k == "sub":
                yield x - y, scale
            elif k in ("mul", "mul_scaled"):
                yield x * y, scale**2
            elif k in ("div", "divide_pair"):
                yield x, y
            elif k == "square":
                yield x * x, scale**2
            elif k == "cube":
                yield x**3, scale**3
            elif k == "affine":
                yield x * y + z * scale, scale**2
            elif k == "factor":
                yield x * (y + z), scale**2
            elif k == "ratio":
                yield x * y + z * scale, scale * (x + y)
            elif k == "self_ratio":
                yield x, x
            elif k == "reciprocal":
                yield scale, x
            elif k == "literal_shift":
                yield 3 * x + scale, 3 * scale
            else:
                raise ValueError(k)


def rounded(n, d, bits):
    """Round a finite rational to the fixture width using integer remainders."""
    assert d != 0
    if not n:
        return 0.0
    neg = (n < 0) != (d < 0)
    n, d = abs(n), abs(d)
    p, emin = (24, -126) if bits == 32 else (53, -1022)
    e = n.bit_length() - d.bit_length()
    if (n << max(-e, 0)) < (d << max(e, 0)):
        e -= 1
    shift = p - 1 - max(emin, e)
    a = n << max(shift, 0)
    b = d << max(-shift, 0)
    f, r = divmod(a, b)
    f += int(2 * r > b or (2 * r == b and f % 2 == 1))
    return math.ldexp(-float(f) if neg else float(f), -shift)
