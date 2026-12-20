/* Execute actual generated AArch64 gadgets against independent C semantics. */
#include <inttypes.h>
#include <stdalign.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#if !defined(__aarch64__)
#error The production TCTI gadget oracle requires a native Apple AArch64 host.
#endif

typedef void (*Gadget)(void);
typedef struct ScalarCase {
    const char *name;
    unsigned operation, width;
    Gadget operation_gadget, load_left, load_right, store;
} ScalarCase;
typedef struct ExtractCase {
    unsigned width, dest, source;
    Gadget load, store;
} ExtractCase;
typedef enum TCGType { TCG_TYPE_I32, TCG_TYPE_I64 } TCGType;
typedef enum TCGOpcode { INDEX_op_shl, INDEX_op_shr, INDEX_op_sar } TCGOpcode;
typedef unsigned TCGReg;
#define TCG_TARGET_NB_REGS 16
#define TCG_REG_TMP 13
#define g_assert_not_reached() abort()
typedef struct TCGContext { uintptr_t stream[64]; unsigned used; } TCGContext;
static void tcg_out64(TCGContext *s, uint64_t value)
{
    if (s->used == sizeof(s->stream) / sizeof(s->stream[0])) abort();
    s->stream[s->used++] = value;
}
static void tcg_out_unary_gadget(TCGContext *s, const void *table[16], unsigned reg)
{
    if (!table[reg]) abort();
    tcg_out64(s, (uintptr_t)table[reg]);
}
static void tcg_out_binary_gadget(TCGContext *s, const void *table[16][16],
                                 unsigned dest, unsigned source)
{
    if (!table[dest][source]) abort();
    tcg_out64(s, (uintptr_t)table[dest][source]);
}
static void tcg_out_ternary_gadget(TCGContext *s, const void *table[16][16][16],
                                  unsigned dest, unsigned left, unsigned right)
{
    if (!table[dest][left][right]) abort();
    tcg_out64(s, (uintptr_t)table[dest][left][right]);
}

#include TCTI_SCALAR_GENERATED

__attribute__((noinline))
static uint64_t execute(const uintptr_t *stream, uint64_t *output)
{
    uintptr_t return_pc = 0, return_pc_address = (uintptr_t)&return_pc;
    uint64_t result;
    __asm__ volatile(
        "ldr x14, %[environment]\n"
        "ldr x15, %[frame]\n"
        "ldr x25, %[return_pc]\n"
        "ldr x28, %[stream]\n"
        "ldr x27, [x28], #8\n"
        "blr x27\n"
        "str x0, %[result]\n"
        : [result] "=m"(result)
        : [environment] "m"(output), [frame] "m"(output),
          [return_pc] "m"(return_pc_address), [stream] "m"(stream)
        : "x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7",
          "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15",
          "x16", "x17", "x24",
          "x25", "x26", "x27", "x28", "x30", "cc", "memory");
    return result;
}

static uint64_t expected(unsigned operation, unsigned width, uint64_t left, uint64_t right)
{
    uint64_t mask = width == 32 ? UINT32_MAX : UINT64_MAX;
    uint64_t a = left & mask, b = right & mask, shift = b & (width - 1);
    uint64_t answer = 0;
    switch (operation) {
    case 0: answer = a + b; break;
    case 1: answer = a - b; break;
    case 2: answer = a * b; break;
    case 3: answer = a & b; break;
    case 4: answer = a & ~b; break;
    case 5: answer = a | b; break;
    case 6: answer = a | ~b; break;
    case 7: answer = a ^ b; break;
    case 8: answer = ~(a ^ b); break;
    case 9: answer = a << shift; break;
    case 10: answer = a >> shift; break;
    case 11:
        answer = a >> shift;
        if (shift && (a & (UINT64_C(1) << (width - 1))))
            answer |= mask << (width - shift);
        break;
    case 12: answer = (a << shift) | (a >> ((width - shift) & (width - 1))); break;
    case 13: answer = (a >> shift) | (a << ((width - shift) & (width - 1))); break;
    case 14:
        if (!a) return b;
        for (uint64_t bit = UINT64_C(1) << (width - 1); !(a & bit); bit >>= 1) answer++;
        break;
    case 15:
        if (!a) return b;
        for (uint64_t bit = 1; !(a & bit); bit <<= 1) answer++;
        break;
    case 16: answer = b ? a / b : 0; break;
    case 17: answer = b ? a % b : a; break;
    default: abort();
    }
    return answer & mask;
}

static uint64_t next_random(uint64_t *seed)
{
    *seed ^= *seed << 13;
    *seed ^= *seed >> 7;
    *seed ^= *seed << 17;
    return *seed;
}

int main(void)
{
    static const uint64_t edges[] = {0, 1, 7, 31, 32, 63, 64, UINT32_MAX,
        UINT64_C(0x80000000), UINT64_C(0x8000000000000000), UINT64_MAX,
        UINT64_C(0xAAAAAAAA55555555), UINT64_C(0x123456789ABCDEF0)};
    uint64_t checks = 0, seed = UINT64_C(0x6C8E9CF570932BD5);
    for (size_t n = 0; n < sizeof(scalar_cases) / sizeof(scalar_cases[0]); n++) {
        const ScalarCase *test = &scalar_cases[n];
        for (unsigned index = 0; index < 425; index++) {
            uint64_t a, b, output = UINT64_C(0xBADDBADDBADDBADD);
            if (index < 169) {
                a = edges[index / 13]; b = edges[index % 13];
            } else {
                a = next_random(&seed); b = next_random(&seed);
            }
            uintptr_t stream[] = {(uintptr_t)test->load_left, a,
                (uintptr_t)test->load_right, b, (uintptr_t)test->operation_gadget,
                (uintptr_t)test->store, 0, (uintptr_t)gadget_exit_tb, 0};
            if (execute(stream, &output)) return 1;
            uint64_t result = test->width == 32 ? (uint32_t)output : output;
            uint64_t reference = expected(test->operation, test->width, a, b);
            if (result != reference) {
                fprintf(stderr, "%s a=%016" PRIx64 " b=%016" PRIx64
                        " got=%016" PRIx64 " expected=%016" PRIx64 "\n",
                        test->name, a, b, result, reference);
                return 2;
            }
            checks++;
        }
    }
    uint64_t output = 0;
    uintptr_t destination_a[] = {(uintptr_t)gadget_movi_i64_arg0, 123,
        (uintptr_t)gadget_st_i64_arg0_arg14, 0, (uintptr_t)gadget_exit_tb, 0};
    uintptr_t destination_b[] = {(uintptr_t)gadget_movi_i64_arg0, 456,
        (uintptr_t)gadget_st_i64_arg0_arg14, 0, (uintptr_t)gadget_exit_tb, 0};
    uintptr_t slot = (uintptr_t)destination_a;
    uintptr_t indirect_stream[] = {(uintptr_t)gadget_br_indirect, (uintptr_t)&slot};
    uintptr_t indirect[] = {(uintptr_t)gadget_movi_i64_arg0,
        (uintptr_t)destination_a, (uintptr_t)gadget_goto_ptr_arg0};
    if (execute(indirect_stream, &output) || output != 123) return 3;
    slot = (uintptr_t)destination_b;
    if (execute(indirect_stream, &output) || output != 456) return 4;
    if (execute(indirect, &output) || output != 123) return 5;
    indirect[1] = 0;
    output = 789;
    if (execute(indirect, &output) || output != 789) return 6;
    uint64_t extract_checks = 0;
    for (size_t n = 0; n < sizeof(extract_cases) / sizeof(extract_cases[0]); n++) {
        const ExtractCase *test = &extract_cases[n];
        TCGType type = test->width == 32 ? TCG_TYPE_I32 : TCG_TYPE_I64;
        uint64_t full_mask = test->width == 32 ? UINT32_MAX : UINT64_MAX;
        for (unsigned pos = 0; pos <= test->width; pos++) {
            for (unsigned len = 0; len <= test->width - pos; len++) {
                for (unsigned is_signed = 0; is_signed < 2; is_signed++) {
                    for (unsigned edge = 0; edge < sizeof(edges) / sizeof(edges[0]); edge++) {
                        TCGContext s = {0};
                        uint64_t value = edges[edge] & full_mask;
                        tcg_out64(&s, (uintptr_t)test->load);
                        tcg_out64(&s, value);
                        if (is_signed)
                            tcg_out_sextract(&s, type, test->dest, test->source, pos, len);
                        else
                            tcg_out_extract(&s, type, test->dest, test->source, pos, len);
                        tcg_out64(&s, (uintptr_t)test->store);
                        tcg_out64(&s, 0);
                        tcg_out64(&s, (uintptr_t)gadget_exit_tb);
                        tcg_out64(&s, 0);
                        output = UINT64_C(0xBADDBADDBADDBADD);
                        if (execute(s.stream, &output)) return 7;
                        uint64_t mask = len == 64 ? UINT64_MAX :
                            len ? (UINT64_C(1) << len) - 1 : 0;
                        uint64_t reference = pos == 64 ? 0 : (value >> pos) & mask;
                        if (is_signed && len && (reference & (UINT64_C(1) << (len - 1))))
                            reference |= ~mask;
                        reference &= full_mask;
                        if ((output & full_mask) != reference) {
                            fprintf(stderr, "%sextract i%u rd=%u rs=%u pos=%u len=%u"
                                    " input=%016" PRIx64 " got=%016" PRIx64
                                    " expected=%016" PRIx64 "\n",
                                    is_signed ? "s" : "", test->width, test->dest,
                                    test->source, pos, len, value, output, reference);
                            return 8;
                        }
                        extract_checks++;
                    }
                }
            }
        }
    }
    printf("TCTI native scalar oracle passed: %" PRIu64
           " operation/width/alias cases, 4 mutable/dynamic chain checks, %" PRIu64
           " exact-emitter extract/sextract cases.\n", checks, extract_checks);
    return 0;
}
