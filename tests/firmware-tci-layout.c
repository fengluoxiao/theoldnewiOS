/* GPL-2.0-or-later. Offline allocator/TCI byte-offset contract, no guest code.
 * Include the actual pinned function bodies; this minimal allocation scaffold
 * does not claim to reproduce the complete QEMU object ABI or an iOS boot.
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <setjmp.h>
#define KiB (1024u)
#define MiB (1024u * KiB)
#define TCG_HIGHWATER (64 * KiB)
#define ROUND_UP(n,a) (((n)+(a)-1)&~((a)-1))
#define MIN(a,b) ((a)<(b)?(a):(b))
#define qatomic_set(p,v) (*(p)=(v))
#define tcg_debug_assert assert
typedef uint32_t tcg_insn_unit;
typedef unsigned TCGOpcode;
/* A conservative representative metadata size, not a reconstructed ABI. */
typedef struct { unsigned char storage[512]; } TranslationBlock;
typedef struct {
    void *code_gen_ptr, *code_gen_highwater, *code_gen_buffer;
    size_t code_gen_buffer_size;
    void *tb_meta_ptr, *tb_meta_end;
    bool tb_meta_next;
    tcg_insn_unit *code_ptr;
} TCGContext;
static const uintptr_t qemu_icache_linesize = 64;
static bool tcg_tb_meta_apart;
static jmp_buf overflow;
static bool tcg_region_alloc(TCGContext *s) { return false; }
static void tcg_raise_tb_overflow(TCGContext *s) { longjmp(overflow, 1); }
static int32_t sextract32(uint32_t v, unsigned start, unsigned bits)
{ return (int32_t)(v << (32-start-bits)) >> (32-bits); }
static uint32_t deposit32(uint32_t v, unsigned start, unsigned bits, uint32_t field)
{
    uint32_t mask = ((1u << bits)-1) << start;
    return (v & ~mask) | ((field << start) & mask);
}
static void tcg_patch32(uint32_t *p, uint32_t v) { *p = v; }
static void tcg_out32(TCGContext *s, uint32_t v) { *s->code_ptr++ = v; }
#include TCI_CONTRACT

static bool emit(TCGContext *s, void *target)
{
    if (setjmp(overflow)) return false;
    tcg_out_op_p(s, 1, target);
    return true;
}
static void range_boundaries(unsigned char *memory)
{
    uint32_t *word = (uint32_t *)(memory + MiB);
    const intptr_t offsets[] = {-524289, -524288, -524287, -4, 1, 524287, 524288};
    for (unsigned i=0; i<sizeof(offsets)/sizeof(offsets[0]); i++) {
        intptr_t off = offsets[i];
        uintptr_t target = (uintptr_t)(word+1) + off;
        bool fits = off >= -524288 && off <= 524287;
        *word = 0;
        assert(patch_reloc(word, 20, target, 0) == fits);
        if (fits) assert(sextract32(*word, 12, 20) == off);
        TCGContext c = {.code_ptr=word};
        assert(emit(&c, (void *)target) == fits);
        if (fits) assert(sextract32(*word, 12, 20) == off);
    }
}
int main(int argc, char **argv)
{
    bool baseline = argc > 1 && !strcmp(argv[1], "baseline");
    unsigned char *memory = aligned_alloc(64, 64 * MiB);
    assert(memory);
    range_boundaries(memory);
    TCGContext c = {.code_gen_ptr=memory, .code_gen_buffer=memory,
        .code_gen_highwater=memory+64*MiB-TCG_HIGHWATER,
        .code_gen_buffer_size=64*MiB, .tb_meta_ptr=memory, .tb_meta_end=memory};
    TranslationBlock *tb = tcg_tb_alloc(&c);
    assert(tb);
    c.code_ptr = c.code_gen_ptr;
    if (baseline) {
        /* Original960KiB native layout fails even at the first bytecode. */
        ptrdiff_t distance = (unsigned char *)tb - (unsigned char *)(c.code_ptr+1);
        assert(tcg_tb_meta_apart && distance > 524287);
        assert(!emit(&c, tb));
        printf("TCI baseline reproduces out-of-range metadata: %td bytes. No guest executed.\n", distance);
    } else {
        unsigned count = 0;
        assert(!tcg_tb_meta_apart);
        while (tb) {
            unsigned char *code = c.code_gen_ptr;
            /* Stress both early exits and the final opcode of large TBs. */
            size_t bytes = 4 + (count % 9) * 8190;
            bytes = (bytes + 3) & ~(size_t)3;
            if (code + bytes > (unsigned char *)c.code_gen_highwater) break;
            for (unsigned tag=0; tag<4; tag++) {
                c.code_ptr = (uint32_t *)code;
                assert(emit(&c, (unsigned char *)tb+tag));
                c.code_ptr = (uint32_t *)(code+bytes-4);
                assert(emit(&c, (unsigned char *)tb+tag));
            }
            c.code_gen_ptr = code+bytes;
            tb = tcg_tb_alloc(&c);
            count++;
        }
        assert(count > 1000);
        printf("TCI adjacent allocator and signed20-bit relocations pass: %u blocks across64MiB. No guest executed.\n", count);
    }
    free(memory);
    return 0;
}
