#include "firmware/engine/tcti/aarch64-tcti/tcti-vector-ops.h"

#include <stdlib.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static unsigned tested[TCTI_VEC_CMPSEL + 1];

static void require(int condition)
{
    if (!condition) abort();
}

static void check(uint32_t op, uint32_t vece, const uint64_t args[5], uint64_t want)
{
    tested[op]++;
    uint64_t got = tcti_vector_apply(op, vece, args);
    if (got != want) {
        fprintf(stderr, "vector op %u vece %u: got=%016llx expected=%016llx\n",
                op, vece, (unsigned long long)got, (unsigned long long)want);
        require(got == want);
    }
}

int main(void)
{
    uint64_t a[5] = {0x7f01ff801234ffffULL, 0x0101010101010001ULL, 0, 0, 0};
    check(TCTI_VEC_MOV, 0, a, a[0]);
    check(TCTI_VEC_ADD, 0, a, 0x800200811335ff00ULL);
    check(TCTI_VEC_SUB, 0, a, 0x7e00fe7f1133fffeULL);
    check(TCTI_VEC_AND, 0, a, 0x0101010000000001ULL);
    check(TCTI_VEC_OR, 0, a, 0x7f01ff811335ffffULL);
    check(TCTI_VEC_XOR, 0, a, 0x7e00fe811335fffeULL);
    check(TCTI_VEC_NOT, 0, a, 0x80fe007fedcb0000ULL);
    check(TCTI_VEC_NEG, 0, a, 0x81ff0180eecc0101ULL);
    check(TCTI_VEC_ABS, 0, a, 0x7f01018012340101ULL);
    check(TCTI_VEC_ANDC, 0, a, 0x7e00fe801234fffeULL);
    check(TCTI_VEC_ORC, 0, a, 0xfffffffefefeffffULL);
    check(TCTI_VEC_NAND, 0, a, 0xfefefefffffffffeULL);
    check(TCTI_VEC_NOR, 0, a, 0x80fe007eecca0000ULL);
    check(TCTI_VEC_EQV, 0, a, 0x81ff017eecca0001ULL);
    check(TCTI_VEC_MUL, 0, a, 0x7f01ff80123400ffULL);
    check(TCTI_VEC_USADD, 0, a, 0x8002ff811335ffffULL);
    check(TCTI_VEC_USSUB, 0, a, 0x7e00fe7f1133fffeULL);
    check(TCTI_VEC_CMP, 0, (uint64_t[5]){0x0000000000008001ULL,
          0x0000000000007fffULL,TCTI_VEC_COND_LTU,0,0}, 0x00000000000000ffULL);
    check(TCTI_VEC_DUP, 1, (uint64_t[5]){0x1234,0,0,0,0}, 0x1234123412341234ULL);
    check(TCTI_VEC_SHLI, 2, (uint64_t[5]){0x0000000200000001ULL,1,0,0,0},
          0x0000000400000002ULL);
    check(TCTI_VEC_SHRI, 2, (uint64_t[5]){0x7f01ff801234ffffULL,1,0,0,0},
          0x3f80ffc0091a7fffULL);
    check(TCTI_VEC_SARI, 2, (uint64_t[5]){0x80000000ffffffffULL,1,0,0,0},
          0xc0000000ffffffffULL);
    check(TCTI_VEC_SHLS, 0, (uint64_t[5]){0x0000000200000001ULL,1,0,0,0},
          0x0000000400000002ULL);
    check(TCTI_VEC_SHRS, 2, (uint64_t[5]){0x7f01ff801234ffffULL,1,0,0,0},
          0x3f80ffc0091a7fffULL);
    check(TCTI_VEC_SARS, 2, (uint64_t[5]){0x7f01ff801234ffffULL,1,0,0,0},
          0x3f80ffc0091a7fffULL);
    check(TCTI_VEC_SHLV, 0, a, 0xfe02fe002468fffeULL);
    check(TCTI_VEC_SHRV, 0, a, 0x3f007f40091aff7fULL);
    check(TCTI_VEC_SARV, 0, a, 0x3f00ffc0091affffULL);
    check(TCTI_VEC_ROTLI, 2, (uint64_t[5]){0x8000000100000001ULL,1,0,0,0},
          0x0000000300000002ULL);
    check(TCTI_VEC_ROTLS, 0, a, 0xfe02ff012468ffffULL);
    check(TCTI_VEC_ROTLV, 0, a, 0xfe02ff012468ffffULL);
    check(TCTI_VEC_ROTRV, 0, a, 0xbf80ff40091affffULL);
    check(TCTI_VEC_BITSEL, 0, (uint64_t[5]){0xffff0000ffff0000ULL,
          0x1234567812345678ULL,0xabcdef01abcdef01ULL,0,0},
          0x1234ef011234ef01ULL);
    check(TCTI_VEC_CMPSEL, 0, (uint64_t[5]){0x0000000000000001ULL,
          0x0000000000000002ULL,0xaaaaaaaaaaaaaaaaULL,0x5555555555555555ULL,
          TCTI_VEC_COND_LTU}, 0x55555555555555aaULL);
    check(TCTI_VEC_SSADD, 0, (uint64_t[5]){0x7f00000000000000ULL,
          0x0100000000000000ULL,0,0,0}, 0x7f00000000000000ULL);
    check(TCTI_VEC_SSSUB, 0, (uint64_t[5]){0x8000000000000000ULL,
          0x0100000000000000ULL,0,0,0}, 0x8000000000000000ULL);
    check(TCTI_VEC_SSADD, 3, (uint64_t[5]){0x7fffffffffffffffULL,1,0,0,0},
          0x7fffffffffffffffULL);
    check(TCTI_VEC_SSSUB, 3, (uint64_t[5]){0x8000000000000000ULL,1,0,0,0},
          0x8000000000000000ULL);
    check(TCTI_VEC_USADD, 3, (uint64_t[5]){UINT64_MAX,1,0,0,0}, UINT64_MAX);
    check(TCTI_VEC_SARI, 3, (uint64_t[5]){0x8000000000000000ULL,1,0,0,0},
          0xc000000000000000ULL);
    check(TCTI_VEC_ROTRV, 3, (uint64_t[5]){1,0x8000000000000000ULL,0,0,0}, 1);
    check(TCTI_VEC_SMIN, 1, (uint64_t[5]){0x80007fff00010002ULL,
          0x7fff800000020001ULL,0,0,0}, 0x8000800000010001ULL);
    check(TCTI_VEC_UMIN, 1, (uint64_t[5]){0x80007fff00010002ULL,
          0x7fff800000020001ULL,0,0,0}, 0x7fff7fff00010001ULL);
    check(TCTI_VEC_SMAX, 0, a, 0x7f01010112340001ULL);
    check(TCTI_VEC_UMAX, 0, a, a[0]);

    {
        uint8_t mem[16] = {0x5a,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0};
        tested[TCTI_VEC_DUP_MEM]++;
        uint64_t duplicated = tcti_vector_apply(TCTI_VEC_DUP_MEM, 0,
                                (uint64_t[5]){(uintptr_t)mem,0,0,0,0});
        require(duplicated == UINT64_C(0x5a5a5a5a5a5a5a5a));
        tested[TCTI_VEC_STORE]++;
        tcti_vector_apply(TCTI_VEC_STORE, 0,
                          (uint64_t[5]){UINT64_C(0x0123456789abcdef),
                                        (uintptr_t)mem,1,0,0});
        require(memcmp(mem+1,"\xef\xcd\xab\x89\x67\x45\x23\x01",8)==0);
        tested[TCTI_VEC_LOAD]++;
        require(tcti_vector_apply(TCTI_VEC_LOAD, 0,
                   (uint64_t[5]){(uintptr_t)mem,1,0,0,0}) ==
               UINT64_C(0x0123456789abcdef));
    }
    for (unsigned op = TCTI_VEC_MOV; op <= TCTI_VEC_CMPSEL; op++) {
        require(tested[op] != 0);
    }
    puts("TCTI scalar-vector semantics pass");
    return 0;
}





