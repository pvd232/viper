/* Each batch fits in U64 and the unscaled sum of squares fits in U128.
   Python checks both bounds on the same inputs before making a plan. */
typedef unsigned int U32;
typedef unsigned long long U64;
typedef unsigned __int128 U128;
_Static_assert(sizeof(U32) == 4 && sizeof(U64) == 8, "unsupported widths");

static void emit(U128 value, U64 *out) {
    out[0] = (U64)value;
    out[1] = (U64)(value >> 64);
}

/* Group equal powers of two. Restore the squared scale after accumulation. */
static void squares(const U32 *restrict x, const U64 *restrict ends,
             const unsigned char *restrict shifts, U64 groups, U64 batch,
             U64 *restrict out) {
    U128 total = 0;
    U64 start = 0;
    for (U64 g = 0; g < groups; ++g) {
        while (start < ends[g]) {
            U64 stop = start + batch;
            if (stop > ends[g]) stop = ends[g];
            U64 sum = 0;
            for (U64 j = start; j < stop; ++j) {
                U64 a = x[j];
                sum += a * a;
            }
            total += (U128)sum << (2 * shifts[g]);
            start = stop;
        }
    }
    emit(total, out);
}

/* Read each limb once and accumulate all three products in the same loop. */
static void quadratic(const U32 *restrict high, const U32 *restrict low,
               U64 count, U64 batch, U64 shift, U64 *restrict out) {
    U128 total = 0;
    for (U64 start = 0; start < count; start += batch) {
        U64 stop = start + batch;
        if (stop > count) stop = count;
        U64 hh = 0, hl = 0, ll = 0;
        for (U64 j = start; j < stop; ++j) {
            U64 a = high[j], b = low[j];
            hh += a * a;
            hl += a * b;
            ll += b * b;
        }
        total += ((U128)hh << (2 * shift)) + ((U128)hl << (shift + 1)) + ll;
    }
    emit(total, out);
}

/* A zero shift identifies the grouped layout. A split uses 1..31 bits. */
typedef struct {
    const U32 *first;
    const void *second;
    const unsigned char *scales;
    U64 count, batch, shift;
} Job;

static void evaluate(const Job *job, U64 *out) {
    if (job->shift)
        quadratic(job->first, job->second, job->count, job->batch, job->shift, out);
    else
        squares(job->first, job->second, job->scales, job->count, job->batch, out);
}

/* Return independent unsigned results. The host performs signed subtraction. */
void energies(const Job *a, const Job *b, U64 *out) {
    evaluate(a, out);
    if (b) evaluate(b, out + 2);
}

/* For a finite binary32 word, value = signed significand * 2^(level - 150).
   Zeros need no precision. Subnormals and the first normal share level 1. */
typedef long long S64;
typedef __int128 S128;

static U32 level(U32 word) {
    U32 e = (word >> 23) & 255;
    return e ? e : 1;
}

static U32 coefficient(U32 word) {
    return (word & 0x7fffff) | ((U32)((word & 0x7f800000) != 0) << 23);
}

static S64 scaled(U32 word, U32 base) {
    /* Zero can have a lower level than base. Its coefficient is still zero. */
    S64 v = (S64)coefficient(word) << ((level(word) - base) & 63);
    S64 sign = -(S64)(word >> 31);
    return (v ^ sign) - sign;
}

/* Scan unsigned magnitudes so neither NaNs nor subnormals need FP arithmetic. */
U32 span32(const U32 *x, U64 n) {
    U32 lo = 0x7fffffff, hi = 0;
    for (U64 i = 0; i < n; ++i) {
        U32 a = x[i] & 0x7fffffff;
        U32 nz = a ? a : 0x7fffffff;
        if (nz < lo) lo = nz;
        if (a > hi) hi = a;
    }
    return (level(hi ? lo : 0) << 8) | level(hi);
}

/* Before row r, sums[j] contains rows 0 .. r-1 of coordinate j.
   Multiplying once by that prefix includes each earlier row exactly once. */
void prefix32(const U32 *restrict x, U64 rows, U64 width, U32 base,
              S64 *restrict sums, U64 *restrict out) {
    S128 total = 0;
    for (U64 j = 0; j < width; ++j) sums[j] = scaled(x[j], base);
    for (U64 i = 1; i < rows; ++i) {
        for (U64 j = 0; j < width; ++j) {
            S64 v = scaled(x[i*width+j], base);
            total += (S128)sums[j] * v;
            sums[j] += v;
        }
    }
    emit((U128)total, out);
}

/* Counting sort by exponent while computing the independent column sums.
   The caller has established the nonzero span and every accumulation bound. */
void pack32(const U32 *restrict x, U64 rows, U64 width, U32 base,
            U32 *restrict digits, U64 *restrict ends, S64 *restrict sums) {
    U64 n = rows * width;
    for (U64 i = 0; i < n; ++i) {
        U32 a = x[i] & 0x7fffffff;
        U32 g = a ? level(a)-base : 0;
        ++ends[g];
    }
    U64 pos[64], offset = 0;
    for (U32 g = 0; g < 64; ++g) {
        pos[g] = offset;
        offset += ends[g];
        ends[g] = offset;
    }
    for (U64 i = 0; i < rows; ++i) {
        for (U64 j = 0; j < width; ++j) {
            U32 word = x[i*width+j];
            U32 g = (word & 0x7fffffff) ? level(word)-base : 0;
            digits[pos[g]++] = coefficient(word);
            sums[j] += scaled(word, base);
        }
    }
}

/* Accumulate only the requested edges. Each block is certified to fit in
   signed 64 bits. The restored blocks and wide tail together fit in 128.
   Multiply negative subtotals by a positive scale (avoid signed left shift). */
typedef long long I64;
typedef __int128 I128;
_Static_assert(sizeof(int) == 4, "unsupported signed width");

void products(const int *rows, const U32 *pairs, U64 n, U64 width, U64 *out,
              const U32 *blocks, U64 count, const I64 *wide, U64 tail) {
    for (U64 p = 0; p < n; ++p) {
        U32 i = pairs[2*p], j = pairs[2*p+1];
        const int *a = rows + width*i, *b = rows + width*j;
        I128 sum = 0;
        U64 start = 0;
        for (U64 g = 0; g < count; ++g) {
            U64 end = blocks[2*g];
            I64 subtotal = 0;
            for (U64 t = start; t < end; ++t)
                subtotal += (I64)a[t] * b[t];
            sum += (I128)subtotal * ((I128)1 << blocks[2*g+1]);
            start = end;
        }
        for (U64 t = 0; t < tail; ++t)
            sum += (I128)wide[tail*i+t] * wide[tail*j+t];
        emit((U128)sum, out + 2*p);
    }
}
