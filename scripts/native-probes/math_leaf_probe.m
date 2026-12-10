// Independent native libSystem oracle; volatile calls prevent constant folding.
#include <math.h>
#include <stdint.h>
#include <errno.h>
#include <string.h>
uint64_t oldnewios_ci_native_math_leaf(unsigned operation, uint64_t bits, int *out_errno) {
    errno = 73;
    uint64_t result = 0;
    if (operation < 4) {
        uint32_t word = (uint32_t)bits;
        float value; memcpy(&value, &word, 4);
        float (*volatile calls[])(float) = {floorf, ceilf, truncf, roundf};
        float answer = calls[operation](value);
        memcpy(&word, &answer, 4); result = word;
    } else {
        double value; memcpy(&value, &bits, 8);
        double (*volatile calls[])(double) = {floor, ceil, trunc, round};
        double answer = calls[operation - 4](value);
        memcpy(&result, &answer, 8);
    }
    *out_errno = errno;
    return result;
}
