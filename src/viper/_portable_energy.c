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
