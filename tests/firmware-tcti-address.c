/* Execute the exact production address lowering with a minimal TCG scaffold. */
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

/* Deliberately leave CONFIG_TCG_INTERPRETER undefined: this tests TCTI alone. */
#define CONFIG_TCG_THREADED_INTERPRETER 1
typedef enum TCGType { TCG_TYPE_I32, TCG_TYPE_I64 } TCGType;
typedef struct TCGTemp { uint64_t value; TCGType type; } TCGTemp;
typedef TCGTemp *TCGv_i32;
typedef TCGTemp *TCGv_i64;
typedef struct TCGContext { TCGType addr_type; } TCGContext;
static TCGContext context;
static TCGContext *tcg_ctx = &context;
static TCGTemp allocated;
static unsigned allocations, extensions;

static TCGv_i64 tcg_temp_ebb_new_i64(void)
{
    allocations++;
    allocated = (TCGTemp){UINT64_MAX, TCG_TYPE_I64};
    return &allocated;
}
static TCGv_i32 temp_tcgv_i32(TCGTemp *temp) { return temp; }
static TCGTemp *tcgv_i64_temp(TCGv_i64 temp) { return temp; }
static void tcg_gen_extu_i32_i64(TCGv_i64 output, TCGv_i32 input)
{
    extensions++;
    output->value = (uint32_t)input->value;
}

#include TCTI_ADDRESS_GENERATED

int main(void)
{
    static const uint32_t edges[] = {0, 1, 0x7fffffff, 0x80000000, 0xffffffff,
        0x00000fff, 0x00001000, 0xfff00000, 0x0ff00000, 0x12345678, 0xaaaaaaaa,
        0x55555555, 0xfffffff8, 0xfffffffe, 0x40000000, 0x08000000};
    uint64_t state = UINT64_C(0xb24ad59f6780c31d), checks = 0;
    for (unsigned index = 0; index < 4096; index++) {
        state ^= state << 13; state ^= state >> 7; state ^= state << 17;
        uint32_t low = index < sizeof(edges) / sizeof(edges[0]) ? edges[index] : (uint32_t)state;
        /* A high-half poison must never reach 64-bit TLB/helper addresses. */
        uint64_t value = ((state | UINT64_C(0x80000000)) << 32) | low;
        for (unsigned is64 = 0; is64 < 2; is64++) {
            TCGTemp original = {value, is64 ? TCG_TYPE_I64 : TCG_TYPE_I32};
            context.addr_type = original.type; allocations = extensions = 0;
            TCGTemp *result = tci_extend_addr(&original);
            uint64_t expected = is64 ? value : low;
            if (result->value != expected || original.value != value ||
                    allocations != !is64 || extensions != !is64 ||
                    (is64 ? result != &original : result == &original)) {
                fprintf(stderr, "TCTI address type=%s input=%016" PRIx64
                        " got=%016" PRIx64 " expected=%016" PRIx64
                        " allocations=%u extensions=%u\n", is64 ? "i64" : "i32",
                        value, result->value, expected, allocations, extensions);
                return 1;
            }
            checks++;
        }
    }
    printf("TCTI address ABI passed: %" PRIu64
           " exact-production I32 high-half poisoning/I64 preservation cases; guest execution=false.\n", checks);
    return 0;
}
