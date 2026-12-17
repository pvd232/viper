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

/* One rounding of a complete expression. The caller checks input range,
 * dimensions and precision before admission. All pointers are call-local.
 * Compile without reassociation or implicit contraction. */
#include <fenv.h>
#include <math.h>

typedef struct {
    size_t rows, width, lanes;
    int single, kind;
    double error, coarse;
    const void *x, *y, *z;
    void *out;
    unsigned char *retry;
} RoundJob;

static inline __attribute__((always_inline)) double two_sum(double a, double b, double *tail) {
    double s = a + b, t = s - a;
    *tail = (a - (s - t)) + (b - t);
    return s;
}

static inline __attribute__((always_inline)) double item(const void *p, size_t i, int single) {
    return single ? ((const float *)p)[i] : ((const double *)p)[i];
}

/* Eight independent sums allow SIMD without reassociating a single lane.
 * Widen before subtraction, multiplication and accumulation.
 * The first moment is needed only for variance. */
enum { SUM32, DOT32, DISTANCE32, VARIANCE32 };
static inline __attribute__((always_inline)) double reduce32(const float *x, const float *y, size_t width,
                              int op, double *first) {
    double q[8] = {0}, a[8] = {0};
    size_t k = 0;
    for (; k + 8 <= width; k += 8) {
        for (size_t j = 0; j < 8; j++) {
            double v = x[k+j];
            if (op == DISTANCE32) v -= (double)y[k+j];
            if (op == VARIANCE32) a[j] += v;
            q[j] += op == SUM32 ? v : v * (op == DOT32 ? (double)y[k+j] : v);
        }
    }
    for (; k < width; k++) {
        double v = x[k];
        if (op == DISTANCE32) v -= (double)y[k];
        if (op == VARIANCE32) a[k%8] += v;
        q[k%8] += op == SUM32 ? v : v * (op == DOT32 ? (double)y[k] : v);
    }
    for (size_t j = 1; j < 8; j++) {
        q[0] += q[j];
        if (op == VARIANCE32) a[0] += a[j];
    }
    if (op == VARIANCE32) *first = a[0];
    return q[0];
}

typedef struct {
    size_t rows, width, lanes;
    const float *x, *y;
    double *moment, *estimate;
} MomentJob;

static void moment_rows(void *opaque, size_t lane) {
    const MomentJob *m = opaque;
    size_t end = (lane+1)*m->rows/m->lanes;
    for (size_t i = lane*m->rows/m->lanes; i < end; i++) {
        const float *x = m->x + i*m->width;
        if (m->y) {
            m->moment[i] = m->estimate[i] =
                reduce32(x, m->y + i*m->width, m->width, DISTANCE32, NULL);
        } else {
            double total;
            double q = reduce32(x, NULL, m->width, VARIANCE32, &total) / m->width;
            double mean = total / m->width;
            m->moment[i] = q;
            m->estimate[i] = q - mean*mean;
        }
    }
}

/* These estimates never authorize release. Python submits the trace to Lean. */
void moments32(size_t rows, size_t width, size_t lanes, const float *x, const float *y,
               double *moment, double *estimate) {
    MomentJob m = {rows, width, lanes, x, y, moment, estimate};
    each(lanes, moment_rows, &m);
}

/* Signed digit dot products. Inputs are [row, digit, coordinate].
 * The caller proves n*maxabs(x)*maxabs(y) < 2^53 for every digit
 * pair. Convert each dot before combining equal powers of the radix.
 * At most six ordered products share a power, safely below INT64_MAX. */
typedef struct {
    size_t rows, width, count, lanes;
    const double *a, *b;
    int64_t *coeff;
} DigitJob;

static void digit_rows(void *opaque, size_t lane) {
    const DigitJob *r = opaque;
    const size_t n=r->width, p=r->count, end=(lane+1)*r->rows/r->lanes;
    const int square=r->a==r->b;
    for (size_t row=lane*r->rows/r->lanes; row<end; ++row) {
        int64_t *z=r->coeff+row*(2*p-1);
        memset(z,0,(2*p-1)*sizeof(*z));
        for (size_t i=0; i<p; ++i) {
            const double *x=r->a+(row*p+i)*n;
            for (size_t j=(square ? i : 0); j<p; ++j) {
                const double *y=r->b+(row*p+j)*n;
                double acc[8]={0};
                size_t k=0;
                for (; k+8<=n; k+=8)
                    for (size_t t=0; t<8; ++t)
                        acc[t]+=x[k+t]*y[k+t];
                for (; k<n; ++k) acc[0]+=x[k]*y[k];
                for (size_t d=4; d; d/=2)
                    for (size_t t=0; t<d; ++t) acc[t]+=acc[t+d];
                z[i+j]+=(int64_t)acc[0]*(square && i!=j ? 2 : 1);
            }
        }
    }
}

int digit_products(size_t rows, size_t width, size_t count, size_t lanes,
                   const double *a, const double *b, int64_t *coeff) {
    if (!count || count>6 || !width || width>(1u<<20) || !lanes || lanes>32)
        return 0;
    DigitJob job={rows,width,count,lanes,a,b,coeff};
    each(lanes,digit_rows,&job);
    return 1;
}

/* Classify the frozen rows by their binary64 encodings. Zero belongs to
 * every grid. Reject subnormals and extreme exponents before any FP work. */
int plane_bias(size_t rows, size_t width, const double *x, double *bias) {
    if (width < 4 || width > (1u << 20)) return 0;
    unsigned s = 0;
    while ((1u << s) < width) ++s;
    for (size_t i = 0; i < rows; ++i) {
        unsigned lo = 2047, hi = 0;
        for (size_t j = 0; j < width; ++j) {
            uint64_t bits;
            memcpy(&bits, &x[i*width+j], sizeof bits);
            bits &= UINT64_MAX >> 1;
            unsigned e = (unsigned)(bits >> 52);
            if (bits && e < lo) lo = e;
            if (e > hi) hi = e;
        }
        if (lo == 2047 && hi == 0) lo = hi = 1023;
        if (lo < 622 || hi > 1422 || hi-lo+2*s > 52) return 0;
        /* top = hi - 1022. After adding x the exponent stays top+s. */
        bias[i] = ldexp(1.5, (int)(hi+s)-1022);
    }
    return 1;
}

/* Fuse the split and both reductions. In units of 2^(top+s-52) and
 * 2^(emin-53), each partial has magnitude at most 2^52 (VectorPlanes).
 * Eight independent lanes permit SIMD without allowing reassociation. */
static inline __attribute__((always_inline)) double
plane_row(const double *x, size_t n, double b, double scale) {
    double h[8] = {0}, l[8] = {0};
    size_t j = 0;
    for (; j+8 <= n; j+=8) {
        for (size_t k = 0; k < 8; ++k) {
            double v = x[j+k], a = (v+b)-b;
            h[k] += a;
            l[k] += v-a;
        }
    }
    for (; j < n; ++j) {
        double v = x[j], a = (v+b)-b;
        h[0] += a;
        l[0] += v-a;
    }
    for (size_t d = 4; d; d /= 2)
        for (size_t k = 0; k < d; ++k) {
            h[k] += h[k+d];
            l[k] += l[k+d];
        }
    return h[0]*scale + l[0]*scale;
}

#if defined(__x86_64__) && !defined(VIPER_PORTABLE_TEST)
#include <cpuid.h>
/* Check hardware and OS save state once at library load. This also works
 * with Clang toolchains that omit the compiler-rt CPU model in shared libs. */
static int vector_fma;
__attribute__((constructor)) static void detect_vector_fma(void) {
    unsigned a,b,c,d;
    const unsigned required = bit_AVX | bit_OSXSAVE | bit_FMA;
    if (!__get_cpuid(1,&a,&b,&c,&d) || (c & required) != required) return;
    __asm__ volatile ("xgetbv" : "=a"(a), "=d"(d) : "c"(0));
    if ((a & 6) != 6 || !__get_cpuid_count(7,0,&a,&b,&c,&d)) return;
    vector_fma = (b & bit_AVX2) != 0;
}

__attribute__((target("avx2")))
static double plane_avx2(const double *x, size_t n, double b, double scale) {
    return plane_row(x,n,b,scale);
}
#endif

typedef struct {
    size_t rows, width, lanes;
    const double *x, *bias;
    double scale, *out;
    unsigned char failed[32];
} PlaneJob;

static void plane_rows(void *opaque, size_t lane) {
    PlaneJob *r = opaque;
    if (fegetround() != FE_TONEAREST) {
        r->failed[lane] = 1;
        return;
    }
    size_t begin = lane*r->rows/r->lanes, end = (lane+1)*r->rows/r->lanes;
#if defined(__x86_64__) && !defined(VIPER_PORTABLE_TEST)
    if (vector_fma) {
        for (size_t i = begin; i < end; ++i)
            r->out[i] = plane_avx2(r->x+i*r->width, r->width, r->bias[i], r->scale);
        return;
    }
#endif
    for (size_t i = begin; i < end; ++i)
        r->out[i] = plane_row(r->x+i*r->width, r->width, r->bias[i], r->scale);
}

int planes64(size_t rows, size_t width, size_t lanes, const double *x,
             const double *bias, double scale, double *out) {
    if (!lanes || lanes > 32) return 0;
    PlaneJob job = {rows, width, lanes, x, bias, scale, out, {0}};
    each(lanes, plane_rows, &job);
    for (size_t i = 0; i < lanes; ++i) if (job.failed[i]) return 0;
    return 1;
}

static inline __attribute__((always_inline)) void rounded_rows_impl(void *opaque, size_t lane) {
    const RoundJob *r = opaque;
    size_t start = lane * r->rows / r->lanes, stop = (lane + 1) * r->rows / r->lanes;
    if (fegetround() != FE_TONEAREST) {
        memset(r->retry + start, 1, stop - start);
        return;
    }
    if (r->kind == 4) {
        /* Exact shift c = h + tail. l is the nearest binary64 to tail.
         * The caller bounds nonzero inputs and h within [2^-100, 2^100]
         * in magnitude, and nonzero tail above 2^-300. Include endpoint
         * rounding in the allowance of 16 binary64 units of roundoff.
         * A zero interval result is retried to canonicalize signed zero. */
        const double h = r->error, l = r->coarse;
        unsigned char *restrict retry = r->retry;
        if (r->single) {
            const float *x = r->x;
            float *restrict out = r->out;
            for (size_t i=start; i<stop; i++) {
                double a=x[i], s=a+h, radius=(fabs(a)+fabs(h))*0x1p-49;
                float lower=(float)(s-radius), upper=(float)(s+radius);
                out[i]=lower;
                retry[i]=(lower!=upper) | (fabsf(lower)<0x1p-125f);
            }
        } else {
            const double *x = r->x;
            double *restrict out = r->out;
            for (size_t i=start; i<stop; i++) {
                double e, s=two_sum(x[i],h,&e), v=e+l;
                double radius=(fabs(e)+fabs(l))*0x1p-49;
                double lower=s+(v-radius), upper=s+(v+radius);
                out[i]=lower;
                retry[i]=(lower!=upper) | (lower==0);
            }
        }
        return;
    }
    if (r->kind == 3) {
        const float *x = r->x;
        float *out = r->out;
        for (size_t i=start; i<stop; i++) {
            double p = 1.0;
            for (size_t j=0; j<r->width; j++) p *= x[i*r->width+j];
            if (p == 0.0) {
                out[i] = 0.0f;
                r->retry[i] = 0;
                continue;
            }
            double radius = fabs(p) * (r->width * 0x1p-50);
            double lower = p-radius, upper = p+radius;
            if (fabs(p) >= 0x1p-125 && lower >= -0x1.fffffep127 &&
                upper <= 0x1.fffffep127 && (float)lower == (float)upper) {
                out[i] = (float)lower;
                r->retry[i] = 0;
            } else {
                r->retry[i] = 1;
            }
        }
        return;
    }
    if (r->kind == 2) {
        /* Admission excludes overflow and nonzero underflow. */
        if (r->single) {
            const float *x=r->x,*y=r->y,*z=r->z;
            float *restrict out=r->out;
            for (size_t i=start;i<stop;i++) out[i]=fmaf(x[i],y[i],z[i])+0.0f;
        } else {
            const double *x=r->x,*y=r->y,*z=r->z;
            double *restrict out=r->out;
            for (size_t i=start;i<stop;i++) out[i]=fma(x[i],y[i],z[i])+0.0;
        }
        memset(r->retry+start,0,stop-start);
        return;
    }
    for (size_t i = start; i < stop; i++) {
        if (r->single && r->width >= 32) {
            const float *x = (const float *)r->x + i*r->width;
            const float *y = r->y ? (const float *)r->y + i*r->width : NULL;
            double s = y ? reduce32(x, y, r->width, DOT32, NULL)
                         : reduce32(x, NULL, r->width, SUM32, NULL);
            /* The binary64 error budget has slack for rounding both bounds.
             * Zero and subnormal results take the compensated path. */
            double lower = s - r->coarse, upper = s + r->coarse;
            if (fabs(s) >= 0x1p-125 && lower >= -0x1.fffffep127 &&
                upper <= 0x1.fffffep127 && (float)lower == (float)upper) {
                ((float *)r->out)[i] = (float)lower;
                r->retry[i] = 0;
                continue;
            }
        }
        double hi[8] = {0}, lo[8] = {0};
        size_t k=0;
        for (; k+8<=r->width; k+=8) {
            size_t pos=i*r->width+k;
            if (r->single) {
                const float *x=r->x,*y=r->y;
                for (size_t j=0;j<8;j++) {
                    double p=(double)x[pos+j]*(r->kind ? (double)y[pos+j] : 1.0), t;
                    hi[j]=two_sum(hi[j],p,&t);
                    lo[j]+=t;
                }
            } else {
                const double *x=r->x,*y=r->y;
                for (size_t j=0;j<8;j++) {
                    double a=x[pos+j], b=r->kind ? y[pos+j] : 1.0, p=a*b, t;
                    hi[j]=two_sum(hi[j],p,&t);
                    lo[j]+=t+(r->kind ? fma(a,b,-p) : 0.0);
                }
            }
        }
        for (;k<r->width;k++) {
            size_t pos = i * r->width + k, j = k % 8;
            double a = item(r->x, pos, r->single);
            double b = r->kind ? item(r->y, pos, r->single) : 1;
            double p = a * b, t;
            hi[j] = two_sum(hi[j], p, &t);
            lo[j] += t + (r->kind && !r->single ? fma(a, b, -p) : 0);
        }
        double sum = 0, corr = 0, tail;
        for (int j = 0; j < 8; j++) {
            sum = two_sum(sum, hi[j], &tail);
            corr += tail + lo[j];
        }
        double s = two_sum(sum, corr, &tail);
        if (r->single) {
            if (fabs(s) > 0x1.fffffep127) {r->retry[i] = 1; continue;}
            float f = (float)s;
            double delta = s - (double)f;
            double step = fabs((double)nextafterf(f, delta < 0 ? -INFINITY : INFINITY) - f);
            ((float *)r->out)[i] = f;
            r->retry[i] = !(f != 0 && isfinite(step) && fabs(delta) + fabs(tail) + 2*r->error < step*0.5);
        } else {
            double step = fabs(nextafter(s, tail < 0 ? -INFINITY : INFINITY) - s);
            ((double *)r->out)[i] = s;
            r->retry[i] = !(fabs(tail) + 2*r->error < step*0.5);
        }
    }
}

#if defined(__x86_64__) && !defined(VIPER_PORTABLE_TEST)
__attribute__((target("avx2,fma")))
static void rounded_rows_avx2(void *job, size_t lane) {
    rounded_rows_impl(job, lane);
}
#endif

static void rounded_rows(void *job, size_t lane) {
#if defined(__x86_64__) && !defined(VIPER_PORTABLE_TEST)
    if (vector_fma) {
        rounded_rows_avx2(job, lane);
        return;
    }
#endif
    rounded_rows_impl(job, lane);
}

void round_columns(size_t rows, size_t width, size_t lanes, int single, int kind,
                   double error, double coarse, const void *x, const void *y, const void *z,
                   void *out, unsigned char *retry) {
    RoundJob r = {rows, width, lanes, single, kind, error, coarse, x, y, z, out, retry};
    each(lanes, rounded_rows, &r);
}

/* Small straight-line integer circuit. The compiler admits only exact
 * binary64 leaves and checks the bound of every intermediate. A register
 * retains both parts of a rounded sum. Ambiguous rows return to the same
 * circuit in arbitrary precision. */
typedef struct {double h, l;} Pair64;
typedef struct {
    size_t rows, lanes, inputs, steps, num, den;
    const int32_t *code;
    const double *const *columns;
    double en, ed, relative;
    int single;
    void *out;
    unsigned char *retry;
} Circuit;

static inline __attribute__((always_inline)) Pair64 combine64(int op, Pair64 a, Pair64 b) {
    double p, t, e;
    if (op == 2) {
        p = a.h * b.h;
        t = fma(a.h, b.h, -p) + (a.h*b.l + a.l*b.h);
    } else {
        p = two_sum(a.h, op ? -b.h : b.h, &e);
        t = e + (op ? a.l-b.l : a.l+b.l);
    }
    Pair64 z;
    z.h = two_sum(p,t,&z.l);
    return z;
}

/* Make the projection lane-local, including the retry decision. Use the
 * preceding positive binary64 encoding to get the same inward spacing as
 * nextafter(z, 0). Invalid denominators use a harmless speculative divisor
 * and always retry. The caller bounds all integer intermediates by 2^400. */
static inline __attribute__((always_inline)) unsigned char
project64(double en, double ed, double *out, Pair64 a, Pair64 b) {
    double scale = fabs(b.h) - (fabs(b.l) + ed);
    int valid = scale > fabs(b.h)*0.5;
    double d = valid ? b.h : 1.0;
    double q = a.h / d;
    double corr = fma(-q, d, a.h) + (a.l - q*b.l);
    double z = q + corr / d;
    int zero = z == 0;
    *out = zero ? 0.0 : z;
    double mag = zero ? 1.0 : fabs(z), prev;
    uint64_t bits;
    memcpy(&bits, &mag, sizeof bits);
    --bits;
    memcpy(&prev, &bits, sizeof prev);
    double step = mag - prev;
    double r = fma(-z,d,a.h), s = z*b.l;
    double residual = r + (a.l-s);
    double error = 0x1p-48 * (fabs(r)+fabs(a.l)+fabs(s))
                    + 2*(en + fabs(z)*ed);
    int exact_zero = (a.h == 0) & (a.l == 0) & (en < 0.5);
    int inside = fabs(residual)+error < step*scale*(0.5-0x1p-46);
    return !(valid & ((zero & exact_zero) | ((!zero) & inside)));
}

/* For a binary32 destination a single binary64 estimate often determines
 * the unique rounding bin. Compare both interval endpoints
 * at the requested width. Ambiguous rows use exact integers. */
static inline __attribute__((always_inline)) void single_rows(const Circuit *c, size_t start, size_t stop) {
    enum { TILE=128 };
    double r[64][TILE];
    for (size_t i=start;i<stop;i+=TILE) {
        size_t n=stop-i<TILE?stop-i:TILE;
        for (size_t j=0;j<c->inputs;j++)
            memcpy(r[j],c->columns[j]+i,n*sizeof(double));
        for (size_t j=0;j<c->steps;j++) {
            const int32_t *p=c->code+3*j;
            const double *a=r[p[1]],*b=r[p[2]];
            double *restrict dst=r[c->inputs+j];
            if (p[0]==2) {
                for (size_t v=0;v<n;v++) dst[v]=a[v]*b[v];
            } else if (p[0]==1) {
                for (size_t v=0;v<n;v++) dst[v]=a[v]-b[v];
            } else {
                for (size_t v=0;v<n;v++) dst[v]=a[v]+b[v];
            }
        }
        const double *a=r[c->num], *b=r[c->den];
        float *restrict out=(float *)c->out+i;
        unsigned char *restrict retry=c->retry+i;
        const double relative=c->relative, en=c->en, ed=c->ed;
        for (size_t v=0;v<n;v++) {
            /* For valid rows |b_exact| >= |b|/2. The radius covers the
             * quotient error, the binary64 divide and rounding both ends.
             * Clamp before narrowing, even on rejected rows. */
            double d=fabs(b[v]);
            int valid=d>2*ed;
            double inv=1.0/(valid ? d : 1.0);
            double q=(b[v]<0 ? -a[v] : a[v])*inv;
            double delta=relative ? relative*fabs(a[v]) : en;
            double radius=4*(delta*inv+fabs(q)*(ed*inv+0x1p-51));
            int safe=(fabs(q)+radius < 0x1p127) & (fabs(q)>=0x1p-125);
            float lo=(float)(safe ? q-radius : 0.0);
            float hi=(float)(safe ? q+radius : 0.0);
            out[v]=lo;
            retry[v]=!(valid & safe & (lo==hi) & (lo!=0.0f));
        }
    }
}

/* Group 32 adjacent rows per instruction to keep dispatch outside the SIMD loop. */
static inline __attribute__((always_inline)) void circuit_rows_impl(void *opaque,size_t lane) {
    const Circuit *c=opaque;
    size_t start=lane*c->rows/c->lanes, stop=(lane+1)*c->rows/c->lanes;
    if (fegetround()!=FE_TONEAREST) {
        memset(c->retry+start,1,stop-start);
        return;
    }
    if (c->single) {single_rows(c,start,stop);return;}
    enum { TILE=32 };
    Pair64 r[64][TILE];
    for (size_t i=start;i<stop;i+=TILE) {
        size_t n=stop-i<TILE?stop-i:TILE;
        for (size_t j=0;j<c->inputs;j++) {
            const double *src=c->columns[j]+i;
            for (size_t v=0;v<n;v++) r[j][v]=(Pair64){src[v],0};
        }
        for (size_t j=0;j<c->steps;j++) {
            const int32_t *p=c->code+3*j;
            const Pair64 *a=r[p[1]],*b=r[p[2]];
            Pair64 *restrict dst=r[c->inputs+j];
            if (p[0]==2) {
                for (size_t v=0;v<n;v++) dst[v]=combine64(2,a[v],b[v]);
            } else if (p[0]==1) {
                for (size_t v=0;v<n;v++) dst[v]=combine64(1,a[v],b[v]);
            } else {
                for (size_t v=0;v<n;v++) dst[v]=combine64(0,a[v],b[v]);
            }
        }
        double *restrict out = (double *)c->out+i;
        unsigned char *restrict retry = c->retry+i;
        const Pair64 *num = r[c->num], *den = r[c->den];
        const double en = c->en, ed = c->ed;
        for (size_t v=0;v<n;v++)
            retry[v]=project64(en,ed,out+v,num[v],den[v]);
    }
}

#if defined(__x86_64__) && !defined(VIPER_PORTABLE_TEST)
__attribute__((target("avx2,fma")))
static void circuit_rows_avx2(void *job, size_t lane) {
    circuit_rows_impl(job, lane);
}
#endif

static void circuit_rows(void *job, size_t lane) {
#if defined(__x86_64__) && !defined(VIPER_PORTABLE_TEST)
    if (vector_fma) {
        circuit_rows_avx2(job, lane);
        return;
    }
#endif
    circuit_rows_impl(job, lane);
}

void run_columns(const size_t *dims,const int32_t *code,const double *const *columns,
                 double en,double ed,double relative,int single,void *out,unsigned char *retry) {
    Circuit c={dims[0],dims[1],dims[2],dims[3],dims[4],dims[5],code,columns,en,ed,relative,single,out,retry};
    each(c.lanes,circuit_rows,&c);
}


/* AdaptivePrecision.lean models normalized products, lattice-separated
 * shifts and quotient projections. The caller supplies immutable inputs and
 * exact fallback operands. Never issue a certificate in a non-IEEE mode. */
#if defined(__clang__) && __has_builtin(__builtin_elementwise_fma)
typedef double V __attribute__((ext_vector_type(2)));
typedef float F __attribute__((ext_vector_type(2)));
#define INLINE static inline __attribute__((always_inline))
#define MA(a,b,c) __builtin_elementwise_fma((a),(b),(c))
#define ABS(x) __builtin_elementwise_abs(x)
#define TOV(f) __builtin_convertvector(f,V)
#define TOF(v) __builtin_convertvector(v,F)
#define BOTH(x) ((V){x,x})
INLINE V get(const double *a) {V t; memcpy(&t,a,sizeof t); return t;}
INLINE V load(const void *a,size_t j,int single) {
  if (!single) return get((const double *)a+j);
  F t; memcpy(&t,(const float *)a+j,sizeof t); return TOV(t);
}
INLINE void put(void *z,size_t j,int single,V a) {
  if(single) { F t=TOF(a); memcpy((float *)z+j,&t,sizeof t); }
  else memcpy((double *)z+j,&a,sizeof a);
}
INLINE void put1(void *z,size_t j,int single,double a) {
  if(single) ((float*)z)[j]=(float)a; else ((double*)z)[j]=a;
}
static inline int badEnv(void) {
#if defined(__aarch64__)
  uint64_t fpcr;
  __asm__ volatile ("mrs %0, fpcr":"=r"(fpcr));
  if (fpcr & ((1ull<<24)|(1ull<<19)|(1ull<<0))) return 1;
#elif defined(__x86_64__)
  uint32_t mxcsr;
  __asm__ volatile ("stmxcsr %0":"=m"(mxcsr));
  if(mxcsr & 0xE040) return 1;
#endif
  return fegetround()!=FE_TONEAREST;
}

int adaptive_ready(void) { return !badEnv(); }
// 16*53 bits require at most 14 words. Every nonzero factor has p bits.
// No intermediate floating-point rounding, including the guard/sticky test.
static size_t multiply_words(const double *x, size_t n, int k, int p, W *a) {
  a[0]=1;
  size_t len=1;
  double grow=p==53?0x1p53:0x1p24;
  for(int j=0;j<k;j++){
    W m=(W)(x[n*j]*grow), carry=0;
    for(size_t i=0;i<len;i++){
      U z=(U)a[i]*m+carry;
      a[i]=(W)z; carry=(W)(z>>64);
    }
    if(carry) a[len++]=carry;
  }
  return len;
}

// A zero exponent scale marks a zero row or one queued for exact refinement.
// The exact-output entry also serves intermediate nodes of the shared evaluator.
int adaptive_words(const double *x, W *words, size_t n, int k, int single) {
  if (k<1 || k>16 || badEnv()) return -1;
  int p=single?24:53;
  size_t stride=(k*p+63)/64;
  for (size_t i=0; i<n; i++) {
    W *row=words+i*stride;
    memset(row,0,stride*sizeof(W));
    multiply_words(x+i,n,k,p,row);
  }
  return 0;
}

static double exact(const double *x,size_t n,int k,int p,double scale) {
  if(!scale) return 0;
  W a[14]={1};
  size_t len=multiply_words(x,n,k,p,a);
  int bits=(int)(64*len)-__builtin_clzll(a[len-1]);
  int shift=bits-p, word=shift>>6, off=shift&63;
  W q=a[word]>>off;
  if(off && (size_t)(word+1)<len) q|=a[word+1]<<(64-off);
  if(shift) {
    int g=(shift-1)>>6;
    W bit=1ULL<<((shift-1)&63), sticky=a[g]&(bit-1);
    for(int i=0;i<g;i++) sticky|=a[i];
    if((a[g]&bit) && (sticky || (q&1))) ++q;
  }
  return ldexp((double)q,shift-p*k)*scale;
}

// Adaptive route. The view is [factor, row], each entry in [1/2,1).
// Scale is a signed power of two or zero. Only normal final results enter here.
INLINE size_t product(const double *x,const double *s,void *out,size_t n,int k,int single) {
  size_t i=0, retries=0;
  for(;i+1<n;i+=2) {
    V h=get(x+i), l=BOTH(0.0);
    for(int j=1;j<k;j++) {
      V y=get(x+j*n+i), z=h*y;
      if(!single) l=MA(l,y,MA(h,y,-z));
      h=z;
    }
    V scale=get(s+i), lo, hi;
    if(single) {
      // Absolute error <= 16*2^-53. Include endpoint rounding.
      lo=TOV(TOF(h-0x1p-47)); hi=TOV(TOF(h+0x1p-47));
    } else {
      // AdaptivePrecision.productWindow. This radius is 8192*U^2.
      lo=h+(l-0x1p-93); hi=h+(l+0x1p-93);
    }
    put(out,i,single,lo*scale);
    if(__builtin_expect((lo[0]!=hi[0]) | (lo[1]!=hi[1]),0)) {
      for(int r=0;r<2;r++) if(lo[r]!=hi[r]) {
        put1(out,i+r,single,exact(x+i+r,n,k,single?24:53,s[i+r])); retries++;
      }
    }
  }
  if(i<n) put1(out,i,single,exact(x+i,n,k,single?24:53,s[i]));
  return retries;
}
// All product widths have the same rule. Constant loop bounds allow unrolling.
#define WIDTH(k) case k:return (int)product(x,s,out,n,k,S);
#define DISPATCH(one) { const int S=one; switch(k){WIDTH(1) WIDTH(2) WIDTH(3) WIDTH(4) \
 WIDTH(5) WIDTH(6) WIDTH(7) WIDTH(8) WIDTH(9) WIDTH(10) WIDTH(11) WIDTH(12) WIDTH(13) \
 WIDTH(14) WIDTH(15) WIDTH(16) default:return -1;}}
int adaptive_products(const double *x,const double *s,void *out,size_t n,int k,int single) {
  if(k<1||k>16||badEnv())return -1;

  if(single) DISPATCH(1)
  DISPATCH(0)
}
INLINE V twosum(V a,V b,V *tail) {
  V s=a+b, z=s-a;
  *tail=(a-(s-z))+(b-z);
  return s;
}
// Fused projection (a*b+c)/(d+e). Admission checks all five columns and
// the denominator before this function runs. Return uncertain row indices.
INLINE int quotient(const void *const *args, void *out, size_t n, int single,
                    uint32_t *idx) {
  int count=0;
  size_t i=0;
  for(;i+1<n;i+=2) {
    V x=load(args[0],i,single), y=load(args[1],i,single);
    V z=load(args[2],i,single), d=load(args[3],i,single), e=load(args[4],i,single);
    V lo,hi;
    if(single) {
      V q=MA(x,y,z)/(d+e), w=ABS(q)*0x1p-48;
      lo=TOV(TOF(q-w)); hi=TOV(TOF(q+w));
    } else {
      V nl,dl,p=x*y, pe=MA(x,y,-p);
      V nh=twosum(p,z,&nl),dh=twosum(d,e,&dl);
      V inv=BOTH(1.)/dh, q=nh*inv;
      V r=MA(-q,dh,nh)+MA(-q,dl,nl+pe);
      V t=r*inv, w=ABS(inv)*0x1p-90;
      lo=q+(t-w); hi=q+(t+w);
    }
    put(out,i,single,lo);
    double cut=single?0x1p-125:0x1p-1021;
    if(__builtin_expect((lo[0]!=hi[0]) | (lo[1]!=hi[1]) |
                        (fabs(lo[0])<cut) | (fabs(lo[1])<cut),0)) {
      for(int j=0;j<2;j++) if(lo[j]!=hi[j] || fabs(lo[j])<cut)idx[count++]=(uint32_t)(i+j);
    }
  }
  if(i<n) idx[count++]=(uint32_t)i;
  return count;
}
int adaptive_quotient(const void *const *args, void *out, size_t n, int single,
                      uint32_t *idx) {
  if(badEnv() || n>INT_MAX) return -1;
  if(single) return quotient(args,out,n,1,idx);
  return quotient(args,out,n,0,idx);
}

// q does not divide p*T. The estimate is too close to the exact answer for
// an output midpoint to lie between them. See AdaptivePrecision.skipScreen.
int adaptive_shift(const void *x,void *out,size_t n,int single,double h,double l) {
  if(badEnv())return -1;
  if(single) {
    const float *restrict a=x;
    float *restrict z=out;
    for(size_t i=0;i<n;i++) z[i]=(float)((double)a[i]+h);
  } else {
    const double *restrict a=x;
    double *restrict z=out;
    for(size_t i=0;i<n;i++){
      double s=a[i]+h, t=s-a[i], e=(a[i]-(s-t))+(h-t);
      z[i]=s+(e+l);
    }
  }
  return 0;
}

#else
int adaptive_ready(void) { return 0; }
#endif
