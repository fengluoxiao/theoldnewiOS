/* Verify actual QEMU memory leaf selection and emission; no guest executes. */
#include <stdbool.h>
#include <inttypes.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define HOST_BIG_ENDIAN 0
#define TCG_TARGET_NB_REGS 16
#define g_assert_not_reached() abort()
typedef enum TCGType { TCG_TYPE_I32, TCG_TYPE_I64 } TCGType;
typedef unsigned TCGReg;
typedef struct TCGContext { uint64_t stream[4]; unsigned used; } TCGContext;
static void tcg_out64(TCGContext *s, uint64_t value)
{
    if (s->used >= 4) abort();
    s->stream[s->used++] = value;
}

#include TCTI_SELECTOR_GENERATED

int main(void)
{
    initialize_selector_tables();
    (void)&tcg_out_binary_gadget;
    const unsigned pages[] = {10, 12, 14};
    const unsigned alignments[] = {MO_UNALN, MO_ALIGN, MO_ALIGN_2, MO_ALIGN_4,
        MO_ALIGN_8, MO_ALIGN_16, MO_ALIGN_32, MO_ALIGN_64};
    const unsigned atomics[] = {MO_ATOM_IFALIGN, MO_ATOM_IFALIGN_PAIR, MO_ATOM_WITHIN16,
        MO_ATOM_WITHIN16_PAIR, MO_ATOM_SUBALIGN, MO_ATOM_NONE};
    uint64_t checks = 0;
    for (unsigned pi=0; pi<3; pi++) {
        target_page_bits = pages[pi];
        for (unsigned store=0; store<2; store++) for (unsigned width=0; width<2; width++)
        for (unsigned size=0; size<4; size++) {
            if (!width && size==3) continue;
            for (unsigned sign=0; sign<(store ? 1u : 2u); sign++)
            for (unsigned be=0; be<(size ? 2u : 1u); be++)
            for (unsigned ai=0; ai<8; ai++) for (unsigned tlbonly=0; tlbonly<2; tlbonly++)
            for (unsigned atomic=0; atomic<6; atomic++)
            for (unsigned split=0; split<(size==3 ? 2u : 1u); split++)
            for (unsigned mmu=0; mmu<32; mmu++) {
                MemOp opc = size | (sign ? MO_SIGN : 0) | (be ? MO_BSWAP : 0) |
                    alignments[ai] | (tlbonly ? MO_ALIGN_TLB_ONLY : 0) | atomics[atomic] |
                    (split ? MO_SPLIT_UL : 0);
                MemOp normalized = opc;
                if (!store && size==3) normalized &= ~MO_SIGN;
                unsigned required = alignments[ai] == MO_ALIGN ? size : alignments[ai] >> MO_ASHIFT;
                if (tlbonly) required = 0;
                bool fast = mmu<6 && target_page_bits==12 && (required==0 || required==size);
                unsigned subtype = fast ? (required==size ? 0 : 1) : 2;
                if (be) subtype = 2;
                unsigned key = normalized & (MO_BSWAP | (store ? MO_SIZE : MO_SSIZE));
                const void *(*expected)[16] = expected_tables[store][width][key][subtype][fast && !be ? mmu : 0];
                if (!expected) abort();
                MemOpIdx oi=make_memop_idx(opc,mmu), want_oi=make_memop_idx(normalized,mmu);
                for (unsigned data=0; data<16; data++) for (unsigned addr=0; addr<16; addr++) {
                    TCGContext s = {{UINT64_C(0xFFFFFFFFFFFFFFFF), UINT64_C(0xFFFFFFFFFFFFFFFF),
                                     UINT64_C(0x123456789ABCDEF0), 0}, 0};
                    tcg_out_tcti_qemu_ldst(&s, store, width ? TCG_TYPE_I64 : TCG_TYPE_I32, data, addr, oi);
                    if (s.used!=2 || s.stream[0]!=(uintptr_t)expected[data][addr] ||
                            s.stream[1]!=want_oi || s.stream[2]!=UINT64_C(0x123456789ABCDEF0)) {
                        fprintf(stderr, "selector mismatch store=%u width=%u opc=%x mmu=%u page=%u d=%u a=%u"
                            " words=%u leaf=%016" PRIx64 " expected=%016" PRIxPTR " oi=%x/%x\n",
                            store, width ? 64:32, opc, mmu, target_page_bits, data, addr, s.used,
                            s.stream[0], (uintptr_t)expected[data][addr], (unsigned)s.stream[1], want_oi);
                        return 2;
                    }
                    checks++;
                }
            }
        }
    }
    if (checks != TCTI_SELECTOR_EXPECTED_CASES) {
        fprintf(stderr, "selector case count mismatch: %" PRIu64 "/%" PRIu64 "\n",
                checks, TCTI_SELECTOR_EXPECTED_CASES);
        return 3;
    }
    printf("TCTI actual memory selector/emitter passed: %" PRIu64
           " width/MMU/endian/alignment/page/register-pair cases; guest execution=false.\n", checks);
    return 0;
}
