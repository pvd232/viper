// Raw 128-bit integer Gram control. Only upper triangular entries are needed.
#include "probe.c"
void gram(const I *z, I n, I rows, U *out) {
    for (I i=0; i<rows; ++i)
        for (I j=i+1; j<rows; ++j) {
            probe(z+i*n,z+j*n,n,out);
            out+=2;
        }
}
