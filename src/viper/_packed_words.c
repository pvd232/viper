/* Internal CPU operations on little-endian signed, two's-complement limbs.
 * Python owns the arrays and validates all extents before dispatch.
 * No floating-point operations and no inter-call scratch. */
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef uint64_t W;
typedef unsigned __int128 U;
typedef int64_t I;

static inline W signword(const W *v, size_t w) { return (W)0 - (v[w - 1] >> 63); }

/* dst += k*x mod 2^(64*n), with sign extension and unsigned carries.
 * A negative k uses the ones' complement of the product plus one. */
static inline void add(W *dst, size_t n, const W *x, size_t w, I k) {
    W ext = signword(x, w), neg = (W)0 - (k < 0), factor = k < 0 ? (W)0 - (W)k : (W)k;
    W carry = 0, extra = k < 0;
    for (size_t i = 0; i < n; ++i) {
        W xi = i < w ? x[i] : ext;
        U p = (U)xi * factor + carry;
        carry = (W)(p >> 64);
        U s = (U)dst[i] + ((W)p ^ neg) + extra;
        dst[i] = (W)s;
        extra = (W)(s >> 64);
    }
}

/* A coordinate-independent linear map applied to every ordered request.
 * No column number, scale, width, or expression name is assumed. */
void project_words(size_t n, size_t k, size_t f, size_t w, size_t d, const W *dots,
                   const I *indices, const I *coef, W *out) {
    /* A full two-word output is a ring modulo 2^128. Unsigned arithmetic
       gives defined wraparound even when an intermediate signed sum is wide.
       The final envelope guarantees unique signed decoding. */
    if (w == 2 && d == 2) {
        for (size_t i = 0; i < n; ++i) {
            for (size_t j = 0; j < f; ++j) {
                U sum = 0;
                for (size_t t = 0; t < k; ++t) {
                    I a = coef[j * k + t];
                    if (!a) continue;
                    const W *p = dots + 2 * (size_t)indices[i * k + t];
                    U v = ((U)p[1] << 64) | p[0];
                    sum += v * (U)a;
                }
                size_t pos = 2 * (i * f + j);
                out[pos] = (W)sum;
                out[pos + 1] = (W)(sum >> 64);
            }
        }
        return;
    }
    for (size_t i = 0; i < n; i++) {
        for (size_t j = 0; j < f; j++) {
            W *dst = out + (i * f + j) * d;
            memset(dst, 0, d * sizeof(W));
            for (size_t t = 0; t < k; t++) {
                I a = coef[j * k + t];
                if (a)
                    add(dst, d, dots + (size_t)indices[i * k + t] * w, w, a);
            }
        }
    }
}

/* Exact magnitude, including the most negative integer. */
static void magnitude(W *m, const W *x, size_t w) {
    W neg = signword(x, w), carry = neg & 1;
    for (size_t i = 0; i < w; i++) {
        U s = (U)(x[i] ^ neg) + carry;
        m[i] = (W)s;
        carry = (W)(s >> 64);
    }
}

/* acc += m*m. Even the largest limb product plus one limb and carry fits U. */
static void square_add(W *acc, size_t n, const W *m, size_t w) {
    for (size_t i = 0; i < w; i++) {
        U carry = 0;
        for (size_t j = 0; j < w; j++) {
            U s = (U)m[i] * m[j] + acc[i + j] + carry;
            acc[i + j] = (W)s;
            carry = s >> 64;
        }
        for (size_t j = i + w; carry && j < n; j++) {
            U s = acc[j] + carry;
            acc[j] = (W)s;
            carry = s >> 64;
        }
    }
}

/* Group zero is the full inventory. Remaining groups use the cheaper
 * of inclusion and exclusion. All addresses refer to the original order.
 * Emit eligible, negative and tie counts, exact sum, and n*sum(x²)-sum(x)². */
static inline int reduce_impl(size_t n, size_t g, size_t w, size_t stride, const W *v, const I *off,
                 const I *take, const uint8_t *omit, I *counts, W *sums, W *variance) {
    size_t a = w + 1, b = 2 * a;
    W *tmp = calloc(a + 4 * b, sizeof(W));
    if (!tmp)
        return 1;
    W *mag = tmp, *all = mag + a, *sq = all + b, *sub = sq + b, *total2 = sub + b;
    for (size_t j = 0; j <= g; j++) {
        W *sum = sums + j * a, *var = variance + j * b;
        I *cnt = counts + 3 * j;
        memset(sq, 0, b * sizeof(W));
        memset(sub, 0, b * sizeof(W));
        memset(total2, 0, b * sizeof(W));
        int complement = j && omit[j - 1];
        if (complement) {
            memcpy(sum, sums, a * sizeof(W));
            memcpy(sq, all, b * sizeof(W));
            memcpy(cnt, counts, 3 * sizeof(I));
        } else {
            memset(sum, 0, a * sizeof(W));
            memset(cnt, 0, 3 * sizeof(I));
        }
        I step = complement ? -1 : 1;
        size_t start = j ? (size_t)off[j - 1] : 0, stop = j ? (size_t)off[j] : n;
        for (size_t p = start; p < stop; p++) {
            const W *x = v + (j ? (size_t)take[p] : p) * stride;
            W nonzero = 0;
            for (size_t t = 0; t < w; t++)
                nonzero |= x[t];
            cnt[0] += step;
            cnt[1] += step * (I)(x[w - 1] >> 63);
            cnt[2] += step * (nonzero == 0);
            add(sum, a, x, w, step);
            magnitude(mag, x, w);
            square_add(complement ? sub : sq, b, mag, w);
        }
        if (complement)
            add(sq, b, sub, b, -1);
        if (!j)
            memcpy(all, sq, b * sizeof(W));
        magnitude(mag, sum, a);
        square_add(total2, b, mag, a);
        memset(var, 0, b * sizeof(W));
        add(var, b, sq, b, cnt[0]);
        add(var, b, total2, b, -1);
    }
    free(tmp);
    return 0;
}

/* Give the compiler constant loop bounds for the common two-limb case.
 * Keep the very same integer operations for all widths. */
int reduce_words(size_t n, size_t g, size_t w, size_t stride, const W *v, const I *off,
                 const I *take, const uint8_t *omit, I *counts, W *sums, W *variance) {
    if (w == 2)
        return reduce_impl(n, g, 2, stride, v, off, take, omit, counts, sums, variance);
    return reduce_impl(n, g, w, stride, v, off, take, omit, counts, sums, variance);
}
