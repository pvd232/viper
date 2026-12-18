// Benchmark control only. Callers provide bounded int64 values and n verified lanes.
typedef long long I;
typedef unsigned long long U;
typedef __int128 W;
typedef unsigned __int128 UW;

static void store(UW sum, U *out) {
    out[0] = (U)sum;
    out[1] = (U)(sum >> 64);
}
void probe(const I *x, const I *y, I n, U *out) {
    UW sum = 0;
    for (I i = 0; i < n; ++i)
        sum += (UW)((W)x[i] * y[i]);
    store(sum, out);
}
void fused(const I *a, const I *b, const I *c, const I *d, I n, U *out) {
    UW sum = 0;
    for (I i = 0; i < n; ++i)
        sum += ((UW)a[i] - b[i]) * ((UW)c[i] - d[i]);
    store(sum, out);
}
