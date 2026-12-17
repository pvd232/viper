// Untrusted CUDA proposals for the two binary32 moment operations.
// One thread per row. Lean checks each outward bound and both endpoint casts.
#include <cuda_runtime.h>
#include <cstdint>
#include <cstdio>
#include <vector>

struct Interval {
    double lo, hi;
};

__device__ static Interval square(Interval a) {
    const double l = (a.lo <= 0 && a.hi >= 0) ? 0 : fmin(fabs(a.lo), fabs(a.hi));
    const double h = fmax(fabs(a.lo), fabs(a.hi));
    return {__dmul_rd(l, l), __dmul_ru(h, h)};
}

__global__ static void moments(const float *x, const float *y, unsigned rows,
                               unsigned width, double *lo, double *hi,
                               float *low, float *high) {
    const size_t row = size_t(blockIdx.x) * blockDim.x + threadIdx.x;
    if (row >= rows) return;
    Interval s{0, 0}, q{0, 0};
    for (unsigned j = 0; j < width; ++j) {
        const size_t k = row * width + j;
        const double a = x[k];
        const double b = y ? y[k] : 0;
        const Interval d{__dsub_rd(a, b), __dsub_ru(a, b)};
        const Interval z = square(d);
        q = {__dadd_rd(q.lo, z.lo), __dadd_ru(q.hi, z.hi)};
        if (!y) s = {__dadd_rd(s.lo, a), __dadd_ru(s.hi, a)};
    }
    if (!y) {
        const Interval ss = square(s);
        const double n = width;
        q = {__ddiv_rd(__dsub_rd(__dmul_rd(n, q.lo), ss.hi), n * n),
             __ddiv_ru(__dsub_ru(__dmul_ru(n, q.hi), ss.lo), n * n)};
    }
    // Both mathematical quantities are nonnegative. Canonicalize negative zero.
    lo[row] = q.lo > 0 ? q.lo : 0;
    hi[row] = q.hi > 0 ? q.hi : 0;
    low[row] = __double2float_rn(lo[row]);
    high[row] = __double2float_rn(hi[row]);
}

#define CHECK(expr) do {                                                     \
    cudaError_t status = (expr);                                             \
    if (status != cudaSuccess) {                                             \
        fprintf(stderr, "%s: %s\n", #expr, cudaGetErrorString(status));      \
        return 2;                                                            \
    }                                                                        \
} while (0)

// Single request per process. No reply until transfer and synchronization succeed.
int main() {
    unsigned char execution[16];
    uint32_t header[4];
    if (fread(execution, 1, 16, stdin) != 16 ||
        fread(header, 4, 4, stdin) != 4 || header[0] != 0x32435356 ||
        header[1] > 1) return 1;
    const unsigned rows = header[2], width = header[3];
    if (!rows || !width || width > (1u << 20) || rows > (1u << 20)) return 1;
    const size_t batch = size_t(rows) * width;
    const size_t count = batch * (1 + header[1]);
    if (count > (1u << 28)) return 1;
    std::vector<float> data(count);
    if (fread(data.data(), 4, count, stdin) != count || fgetc(stdin) != EOF ||
        ferror(stdin)) return 1;
    float *in = nullptr;
    double *out = nullptr;
    const size_t bytes = size_t(rows) * 24;
    CHECK(cudaMalloc(&in, count * 4));
    CHECK(cudaMalloc(&out, bytes));
    CHECK(cudaMemcpy(in, data.data(), count * 4, cudaMemcpyHostToDevice));
    auto *words = reinterpret_cast<float *>(out + 2 * rows);
    moments<<<(rows + 127) / 128, 128>>>(in, header[1] ? in + batch : nullptr,
                                        rows, width, out, out + rows, words, words + rows);
    CHECK(cudaGetLastError());
    CHECK(cudaDeviceSynchronize());
    std::vector<unsigned char> reply(bytes);
    CHECK(cudaMemcpy(reply.data(), out, bytes, cudaMemcpyDeviceToHost));
    CHECK(cudaFree(out));
    CHECK(cudaFree(in));
    return fwrite(execution, 1, 16, stdout) == 16 &&
           fwrite(reply.data(), 1, bytes, stdout) == bytes && fflush(stdout) == 0 ? 0 : 3;
}
