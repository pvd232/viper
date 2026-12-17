/* Optional exact CPU kernels, private to _portable_radix.py.
 * The Python layer proves capacity in unbounded integers and owns all buffers.
 * Every lane writes disjoint rows or result slots. No process-global scratch.
 * Compile explicitly with python -m viper._portable_radix.
 */
#include <limits.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#if defined(__APPLE__) && !defined(VIPER_PORTABLE_TEST)
#include <dispatch/dispatch.h>
#else
#include <pthread.h>
#endif
#if defined(__aarch64__) && !defined(VIPER_PORTABLE_TEST)
#include <arm_neon.h>
#endif

typedef unsigned __int128 U;
typedef __int128 S;
typedef uint64_t W;
typedef int64_t I;

typedef void (*Work)(void *, size_t);
#if !defined(__APPLE__) || defined(VIPER_PORTABLE_TEST)
typedef struct {
    Work fn;
    void *ctx;
    size_t index;
} Ticket;
static void *worker(void *data) {
    Ticket *t = data;
    t->fn(t->ctx, t->index);
    return NULL;
}
#endif

/* Bounded, synchronous fork/join. Resource pressure degrades to serial work. */
static void each(size_t lanes, Work fn, void *ctx) {
    if (lanes == 1) {
        fn(ctx, 0);
        return;
    }
#if defined(__APPLE__) && !defined(VIPER_PORTABLE_TEST)
    dispatch_apply_f(lanes, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ctx, fn);
#else
    Ticket tickets[32];
    pthread_t ids[32];
    size_t active = 0;
    for (size_t i = 1; i < lanes; i++) {
        tickets[i] = (Ticket){fn, ctx, i};
        if (pthread_create(&ids[active], NULL, worker, &tickets[i]) == 0)
            active++;
        else
            fn(ctx, i);
    }
    fn(ctx, 0);
    for (size_t i = 0; i < active; i++)
        pthread_join(ids[i], NULL);
#endif
}

static inline S reduce_block(const I *x, const I *y, size_t n) {
    S a = 0, b = 0, c = 0, d = 0;
    size_t i = 0;
    for (; n - i >= 4; i += 4) {
        a += (S)x[i] * y[i];
        b += (S)x[i + 1] * y[i + 1];
        c += (S)x[i + 2] * y[i + 2];
        d += (S)x[i + 3] * y[i + 3];
    }
    for (; i < n; i++)
        a += (S)x[i] * y[i];
    return a + b + c + d;
}
/* Add a signed double word shifted by any number of bits, modulo 2^(64*len).
   Sign extension and carry are unsigned. The final width proof permits decoding. */
static inline void add_shift(W *dst, size_t len, S value, size_t shift) {
    size_t base = shift / 64;
    unsigned off = shift % 64;
    U bits = (U)value << off;
    W neg = (W)0 - (W)(value < 0);
    W tail = off ? (((W)((U)value >> 64)) >> (64 - off)) | (neg << off) : neg;
    W carry = 0;
    for (size_t i = base; i < len; i++) {
        size_t j = i - base;
        W src = j == 0 ? (W)bits : j == 1 ? (W)(bits >> 64) : j == 2 ? tail : neg;
        U v = (U)dst[i] + src + carry;
        dst[i] = (W)v;
        carry = (W)(v >> 64);
        if (j >= 2 && carry == (W)(value < 0))
            break;
    }
}

static inline U mag(S v) { return v < 0 ? (U)0 - (U)v : (U)v; }
static inline void two(S value, unsigned b, I *lo, I *hi) {
    U a = mag(value);
    I x = (I)(a & (((W)1 << b) - 1)), y = (I)(a >> b);
    *lo = value < 0 ? -x : x;
    *hi = value < 0 ? -y : y;
}
/* Get exact integral units directly from a binary32 bit pattern. The caller
   has verified finiteness and proven 2*L*maxabs(unit) <= 2^127-1. */
static inline I exponent(W u) {
    W e = (u >> 23) & 255;
    return (I)(e ? e : 1) - 150;
}
static inline W mantissa(W u) {
    return (u & 0x7fffffULL) | ((((u >> 23) & 255) != 0) ? 8388608ULL : 0ULL);
}
static inline uint32_t bits(const uint8_t *x) {
    uint32_t u;
    __builtin_memcpy(&u, x, 4);
    return u;
}
static inline S unpack(uint32_t u, unsigned k) {
    W m = mantissa(u);
    if (!m)
        return 0;
    S a = (S)((U)m << (unsigned)(exponent(u) + k));
    return (u >> 31) ? -a : a;
}

/* Record a conservative exponent for each column. Raw bits are little-endian.
 * Ignoring trailing significand zeros can only decline a valid optimization.
 * The largest absolute word and least exponent certify every later shift. */
uint32_t inspect32(const uint8_t *x, size_t rows, size_t n, uint32_t *floor) {
    uint32_t largest = 0;
    for (size_t j = 0; j < n; j++)
        floor[j] = 255;
    for (size_t i = 0; i < rows; i++)
        for (size_t j = 0; j < n; j++) {
            uint32_t a = bits(x + 4 * (i * n + j)) & 0x7fffffffU;
            uint32_t e = a ? ((a >> 23) ? (a >> 23) : 1U) : 255U;
            if (e < floor[j])
                floor[j] = e;
            if (a > largest)
                largest = a;
        }
    return largest;
}

enum Route { DIRECT, TWO, TOOM, WIDE, MATRIX, SPARSE };
typedef struct {
    size_t n, ng, nr, lanes;
    W lcm;
    unsigned k, b;
    size_t u, shift, d, kind, words, jobs;
} Shape;
static Shape shape(const I *p) {
    return (Shape){p[0], p[1], p[2], p[3],  p[4],  (unsigned)p[5], (unsigned)p[6],
                   p[7], p[8], p[9], p[10], p[11], p[12]};
}
typedef struct {
    Shape s;
    const uint8_t *x;
    const I *offsets, *members, *take, *cols;
    S *bank;
    void *out;
    I *tail;
    int8_t *top;
} Pack;
static void group_fit(void *arg, size_t h) {
    Pack *p = arg;
    size_t n = p->s.n;
    size_t start = p->s.ng * h / p->s.lanes, end = p->s.ng * (h + 1) / p->s.lanes;
    for (size_t g = start; g < end; g++) {
        size_t low = p->offsets[g], high = p->offsets[g + 1];
        S *dst = p->bank + g * n;
        const uint8_t *x = p->x + p->members[low] * n * 4;
        for (size_t c = 0; c < n; c++)
            dst[c] = unpack(bits(x + 4 * c), p->s.k);
        for (size_t j = low + 1; j < high; j++) {
            x = p->x + p->members[j] * n * 4;
            for (size_t c = 0; c < n; c++)
                dst[c] += unpack(bits(x + 4 * c), p->s.k);
        }
        S mul = (S)(p->s.lcm / (high - low));
        if (mul != 1)
            for (size_t c = 0; c < n; c++)
                dst[c] *= mul;
    }
}

/* Survey exact residuals after mean formation. Only low bits affect support.
 * Counts depend on the canonical differences, including cancellation. */
static void count_low(void *arg, size_t lane) {
    Pack *p = arg;
    Shape s = p->s;
    size_t n = s.n;
    W mask = ((W)1 << s.shift) - 1;
    for (size_t i = s.nr * lane / s.lanes; i < s.nr * (lane + 1) / s.lanes; i++) {
        const S *x = p->bank + p->take[2 * i] * n;
        I rhs = p->take[2 * i + 1];
        const S *y = rhs < 0 ? NULL : p->bank + rhs * n;
        I count = 0;
        for (size_t c = 0; c < n; c++)
            count += (((W)x[c] - (y ? (W)y[c] : 0)) & mask) != 0;
        p->tail[i] = count;
    }
}

void mean_bank(const uint8_t *x, const I *meta, const I *offsets, const I *members, S *bank) {
    Pack p = {.s = shape(meta), .x = x, .offsets = offsets, .members = members, .bank = bank};
    each(p.s.lanes, group_fit, &p);
}
void survey(const I *meta, const I *take, S *bank, I *counts) {
    Pack p = {.s = shape(meta), .take = take, .bank = bank, .tail = counts};
    each(p.s.lanes, count_low, &p);
}

/* Store 1, 2, 4 or 8 bytes per residual for constant-time indexed reads.
 * Little-endian hosts only. memcpy avoids alignment and aliasing assumptions. */
static inline size_t low_bytes(size_t shift) {
    return shift <= 8 ? 1 : shift <= 16 ? 2 : shift <= 32 ? 4 : 8;
}
static inline W read_low(const int8_t *low, size_t c, size_t bytes) {
    W v = 0;
    if (bytes == 1)
        return (uint8_t)low[c];
    if (bytes == 2)
        memcpy(&v, low + 2 * c, 2);
    else if (bytes == 4)
        memcpy(&v, low + 4 * c, 4);
    else
        memcpy(&v, low + 8 * c, 8);
    return v;
}

/* Prefix offsets and column lists address the compact low plane.
 * A signed arithmetic shift implements floor division for both signs. */
static inline void encode_sparse(Pack *p, size_t i, const S *x, const S *y) {
    Shape s = p->s;
    size_t n = s.n, bytes = low_bytes(s.shift);
    I *base = (I *)p->out + i * n;
    I *entries = p->tail + s.nr + 1;
    int8_t *low = p->top + s.nr + i * n * bytes;
    W mask = ((W)1 << s.shift) - 1;
    I at = p->tail[i];
    for (size_t c = 0; c < n; c++) {
        S v = x[c] - (y ? y[c] : 0);
        base[c] = (I)(v >> s.shift);
        W rem = (W)v & mask;
        if (bytes == 1)
            low[c] = (int8_t)rem;
        else if (bytes == 2)
            memcpy(low + 2 * c, &rem, 2);
        else if (bytes == 4)
            memcpy(low + 4 * c, &rem, 4);
        else
            memcpy(low + 8 * c, &rem, 8);
        if (rem) {
            if (at >= p->tail[i + 1]) {
                p->top[i] = 1;
                return;
            }
            entries[at++] = (I)c;
        }
    }
    p->top[i] = (int8_t)(at != p->tail[i + 1]);
}

/* Finish the means and emit exactly one layout. A right ID of -1 denotes
 * a single mean. The shared integer denominator never enters the inner loop. */
static void encode(void *arg, size_t lane) {
    Pack *p = arg;
    Shape s = p->s;
    size_t u = s.u, n = s.n, r = s.nr, b = s.b, h = n - u, d = s.d;
    size_t start = r * lane / s.lanes, end = r * (lane + 1) / s.lanes;
    I mask = ((I)1 << b) - 1, half = (I)1 << (b - 1);
    for (size_t i = start; i < end; i++) {
        const S *x = p->bank + p->take[2 * i] * n;
        I rhs = p->take[2 * i + 1];
        const S *y = rhs < 0 ? NULL : p->bank + rhs * n;
        for (size_t c = 0; c < h; c++) {
            size_t col = p->cols[u + c];
            S v = x[col] - (y ? y[col] : 0);
            two(v, 58, p->tail + i * h + c, p->tail + (i + r) * h + c);
        }
        if (s.kind == SPARSE) {
            encode_sparse(p, i, x, y);
            continue;
        }
        if (s.kind == DIRECT) {
            I *row = (I *)p->out + i * u;
            /* Every column is in its original position at shift zero. */
            if (s.shift == 0 && u == n) {
                for (size_t c = 0; c < n; c++)
                    row[c] = (I)(x[c] - (y ? y[c] : 0));
                continue;
            }
            for (size_t c = 0; c < u; c++) {
                size_t j = p->cols[c];
                row[c] = (I)((x[j] - (y ? y[j] : 0)) >> s.shift);
            }
            continue;
        }
        if (s.kind == TWO) {
            /* The three SIMD planes have a fixed order. Emit each once,
             * avoiding the variable-length matrix encoder and its scratch. */
            int32_t *row = (int32_t *)p->out + i * u;
            for (size_t c = 0; c < u; c++) {
                size_t j = p->cols[c];
                S v = (x[j] - (y ? y[j] : 0)) >> s.shift;
                I lo = (I)((U)(v + half) & (U)mask) - half;
                I hi = (I)((v - lo) >> b);
                row[c] = (int32_t)lo;
                row[r * u + c] = (int32_t)hi;
                row[2 * r * u + c] = (int32_t)(lo + hi);
            }
            continue;
        }
        if (s.kind == WIDE) {
            I *row = (I *)p->out + i * u;
            for (size_t c = 0; c < u; c++) {
                I lo, hi;
                two(x[c] - (y ? y[c] : 0), b, &lo, &hi);
                row[c] = lo;
                row[c + r * u] = lo + hi;
                p->top[i * u + c] = (int8_t)hi;
            }
            continue;
        }
        for (size_t c = 0; c < u; c++) {
            size_t j = p->cols[c];
            S v = (x[j] - (y ? y[j] : 0)) >> s.shift;
            I digits[10];
            /* Centered low residues guarantee a symmetric envelope, including ties. */
            for (size_t k = 0; k + 1 < d; k++) {
                I low = (I)((U)(v + half) & (U)mask) - half;
                digits[k] = low;
                v = (v - low) >> b;
            }
            digits[d - 1] = (I)v;
            size_t t = d;
            if (s.kind == TOOM) {
                I a = digits[0], m = digits[1], z = digits[2];
                t = 5;
                digits[1] = a + m + z;
                digits[2] = a - m + z;
                digits[3] = a + 2 * m + 4 * z;
                digits[4] = z;
            } else {
                for (size_t g = 0; g < d; g++)
                    for (size_t k = g + 1; k < d; k++)
                        digits[t++] = digits[g] + digits[k];
            }
            for (size_t g = 0; g < t; g++) {
                size_t at = (g * r + i) * u + c;
                if (s.kind == MATRIX)
                    ((double *)p->out)[at] = (double)digits[g];
                else
                    ((int32_t *)p->out)[at] = (int32_t)digits[g];
            }
        }
    }
}

void pack32(const I *meta, const I *take, S *bank, const I *cols, void *out, I *tail,
            int8_t *top) {
    Pack p = {.s = shape(meta),
              .take = take,
              .cols = cols,
              .bank = bank,
              .out = out,
              .tail = tail,
              .top = top};
    each(p.s.lanes, encode, &p);
}

static inline I dot32(const int32_t *x, const int32_t *y, size_t n) {
#if defined(__aarch64__) && !defined(VIPER_PORTABLE_TEST)
    int64x2_t a = {0, 0}, b = {0, 0}, c = {0, 0}, d = {0, 0};
    size_t i = 0;
    for (; n - i >= 8; i += 8) {
        int32x4_t x0 = vld1q_s32(x + i), y0 = vld1q_s32(y + i), x1 = vld1q_s32(x + i + 4),
                  y1 = vld1q_s32(y + i + 4);
        a = vmlal_s32(a, vget_low_s32(x0), vget_low_s32(y0));
        b = vmlal_high_s32(b, x0, y0);
        c = vmlal_s32(c, vget_low_s32(x1), vget_low_s32(y1));
        d = vmlal_high_s32(d, x1, y1);
    }
    I v = vaddvq_s64(vaddq_s64(vaddq_s64(a, b), vaddq_s64(c, d)));
    for (; i < n; i++)
        v += ((I)x[i]) * y[i];
    return v;

#else
    /* A widening scalar expression also allows compiler vectorization on x86. */
    I sum = 0;
    for (size_t i = 0; i < n; i++)
        sum += (I)x[i] * y[i];
    return sum;
#endif
}
typedef struct {
    Shape s;
    const I *ij, *tail;
    const void *data;
    const int8_t *top;
    W *out;
} Job;

/* Precision outliers pay a four-product cost only on the residual columns. */
static void residual(const Job *j, size_t a, size_t c, W *dst) {
    size_t h = j->s.n - j->s.u, size = j->s.words, off = j->s.nr * h;
    const I *x = j->tail + a * h, *y = j->tail + c * h;
    S p0 = 0, p1 = 0, p2 = 0;
    for (size_t v = 0; v < h; v++) {
        I A = x[v], B = x[v + off], C = y[v], D = y[v + off];
        p0 += (S)A * C;
        p1 += (S)A * D + (S)B * C;
        p2 += (S)B * D;
    }
    add_shift(dst, size, p0, 0);
    add_shift(dst, size, p1, 58);
    add_shift(dst, size, p2, 116);
}

/* Count low-low products exactly once, along the shorter index list.
 * This also handles identical rows, overlapping supports and ordered repeats. */
static inline void sparse_dot(const Job *j, size_t a, size_t b, W *dst) {
    Shape s = j->s;
    size_t n = s.n, bytes = low_bytes(s.shift);
    if (j->tail[a + 1] - j->tail[a] > j->tail[b + 1] - j->tail[b]) {
        size_t tmp = a;
        a = b;
        b = tmp;
    }
    const I *x = (const I *)j->data + a * n, *y = (const I *)j->data + b * n;
    S big = reduce_block(x, y, n);
    const I *entries = j->tail + s.nr + 1;
    const int8_t *lo = j->top + s.nr;
    const int8_t *rx = lo + a * n * bytes, *ry = lo + b * n * bytes;
    S cross = 0, overlap = 0;
    for (I t = j->tail[a]; t < j->tail[a + 1]; t++) {
        size_t c = (size_t)entries[t];
        S v = read_low(rx, c, bytes);
        cross += v * y[c];
        overlap += v * read_low(ry, c, bytes);
    }
    for (I t = j->tail[b]; t < j->tail[b + 1]; t++) {
        size_t c = (size_t)entries[t];
        cross += (S)read_low(ry, c, bytes) * x[c];
    }
    add_shift(dst, s.words, big, 2 * s.shift);
    add_shift(dst, s.words, cross, s.shift);
    add_shift(dst, s.words, overlap, 0);
}

static void ordered(void *arg, size_t lane) {
    Job *j = arg;
    Shape s = j->s;
    size_t r = s.nr, b = s.b, u = s.u, shift = 2 * s.shift, d = s.d, words = s.words;
    size_t t = s.kind == TOOM ? 5 : d * (d + 1) / 2;
    size_t start = s.jobs * lane / s.lanes, end = s.jobs * (lane + 1) / s.lanes;
    for (size_t k = start; k < end; k++) {
        size_t a = j->ij[k * 2], c = j->ij[k * 2 + 1];
        W *dst = j->out + k * words;
        memset(dst, 0, words * sizeof(W));
        if (s.kind == SPARSE) {
            sparse_dot(j, a, c, dst);
            continue;
        }
        if (s.kind == DIRECT) {
            S value = reduce_block((const I *)j->data + a * u, (const I *)j->data + c * u, u);
            add_shift(dst, words, value, shift);
        } else if (s.kind == WIDE) {
            const I *x = (const I *)j->data + a * u, *y = (const I *)j->data + c * u;
            const int8_t *hi = j->top + a * u, *hj = j->top + c * u;
            int32_t small = 0;
            for (size_t v = 0; v < u; v++)
                small += (int32_t)hi[v] * hj[v];
            S low = reduce_block(x, y, u), both = reduce_block(x + r * u, y + r * u, u);
            add_shift(dst, words, low, 0);
            add_shift(dst, words, both - low - small, b);
            add_shift(dst, words, small, 2 * b);
        } else {
            I vals[10];
            for (size_t l = 0; l < t; l++) {
                if (s.kind == MATRIX)
                    vals[l] = ((const I *)j->data)[l * s.jobs + k];
                else {
                    const int32_t *v = (const int32_t *)j->data + l * r * u;
                    vals[l] = dot32(v + a * u, v + c * u, u);
                }
            }
            if (s.kind == TOOM) {
                /* Recover the degree-four polynomial. The identities prove both
                   divisions exact, including for negative coefficients. */
                S A = vals[0], B = vals[1], C = vals[2], D = vals[3], E = vals[4];
                S even = (B + C) / 2 - A - E, odd = (B - C) / 2;
                S third = (D - A - 4 * even - 16 * E - 2 * odd) / 6;
                add_shift(dst, words, A, shift);
                add_shift(dst, words, odd - third, shift + b);
                add_shift(dst, words, even, shift + 2 * b);
                add_shift(dst, words, third, shift + 3 * b);
                add_shift(dst, words, E, shift + 4 * b);
            } else {
                size_t pos = d;
                for (size_t v = 0; v < d; v++) {
                    add_shift(dst, words, vals[v], shift + 2 * b * v);
                    for (size_t f = v + 1; f < d; f++) {
                        S mixed = (S)vals[pos++] - vals[v] - vals[f];
                        add_shift(dst, words, mixed, shift + b * (v + f));
                    }
                }
            }
        }
        if (s.n > u)
            residual(j, a, c, dst);
    }
}

void execute(const I *meta, const I *ij, const I *tail, const void *data, const int8_t *top,
             W *out) {
    Job j = {shape(meta), ij, tail, data, top, out};
    each(j.s.lanes, ordered, &j);
}
