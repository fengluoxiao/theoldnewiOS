/* GPL-2.0-or-later. Actual QEMU frame allocator with a minimal host scaffold.
 * No guest code or boot; checks positive spill bounds and overflow handling. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <setjmp.h>
#include <stdlib.h>
typedef enum { TCG_TYPE_I32, TCG_TYPE_I64, TCG_TYPE_I128, TCG_TYPE_V64,
               TCG_TYPE_V128, TCG_TYPE_V256, TCG_TYPE_PTR = TCG_TYPE_I64 } TCGType;
typedef unsigned TCGReg;
typedef struct TCGTemp {
    TCGType type, base_type;
    unsigned temp_subindex, mem_allocated;
    intptr_t mem_offset;
    struct TCGTemp *mem_base;
} TCGTemp;
typedef struct {
    intptr_t frame_start, frame_end, current_frame_offset;
    TCGTemp *frame_temp;
} TCGContext;
#define TCG_REG_CALL_STACK 15
#define TCG_TARGET_STACK_ALIGN 16
#define MIN(a,b) ((a) < (b) ? (a) : (b))
#define ROUND_UP(n,a) (((n)+(a)-1)&~((a)-1))
#define g_assert_not_reached() abort()
static jmp_buf overflow;
static unsigned checks, rejected;
static bool baseline;
static unsigned tcg_type_size(TCGType type)
{
    static const unsigned sizes[] = {4, 8, 16, 8, 16, 32};
    return sizes[type];
}
static TCGTemp *tcg_global_reg_new_internal(TCGContext *s, TCGType t, TCGReg r, const char *n)
{
    static TCGTemp frame;
    (void)s; (void)t; (void)r; (void)n;
    return &frame;
}
static void tcg_raise_tb_overflow(TCGContext *s) { (void)s; longjmp(overflow, 1); }
static int exercise_frame(void *base, void *allocation, size_t bytes);
#include TCTI_FRAME_CONTRACT

static bool slot_inside(uintptr_t base, uintptr_t low, size_t bytes, intptr_t off, size_t size)
{
    if (off < 0 || base < low || base - low > bytes) return false;
    size_t used = base - low;
    if ((uintptr_t)off > bytes - used) return false;
    used += off;
    return size <= bytes - used;
}

static int exercise_frame(void *base, void *allocation, size_t bytes)
{
    uintptr_t low = (uintptr_t)allocation, start = (uintptr_t)base;
    /* Every legal offset/width emitted for the argument and spill areas. */
    for (unsigned type = TCG_TYPE_I32; type <= TCG_TYPE_V256; type++) {
        size_t size = tcg_type_size(type), alignment = MIN(size, 16);
        for (intptr_t off = 0; off + (intptr_t)size <= (intptr_t)(TCG_STATIC_CALL_ARGS_SIZE + TCG_STATIC_FRAME_SIZE); off += alignment) {
            checks++;
            if (!slot_inside(start, low, bytes, off, size)) { rejected++; continue; }
            assert((start + off) % alignment == 0);
            unsigned char pattern[32], result[32];
            memset(pattern, (int)(off ^ type), size);
            memcpy((void *)(start + off), pattern, size);
            memcpy(result, (void *)(start + off), size);
            assert(!memcmp(pattern, result, size));
        }
    }
    if (baseline) { assert(rejected == checks); return 0; }
    assert(rejected == 0);
    assert(bytes >= TCG_STATIC_CALL_ARGS_SIZE + TCG_STATIC_FRAME_SIZE);
    for (unsigned type = TCG_TYPE_I32; type <= TCG_TYPE_V256; type++) {
        TCGContext s = {0};
        initialize_frame(&s);
        s.current_frame_offset = s.frame_start;
        unsigned size = tcg_type_size(type);
        while (s.current_frame_offset + size <= s.frame_end) {
            TCGTemp ts = {.type=type, .base_type=type};
            temp_allocate_frame(&s, &ts);
            assert(ts.mem_allocated && ts.mem_base == s.frame_temp);
            assert(ts.mem_offset >= TCG_STATIC_CALL_ARGS_SIZE);
            assert(slot_inside(start, low, bytes, ts.mem_offset, size));
            checks++;
        }
        /* Frame exhaustion must restart translation, never permit a store. */
        if (!setjmp(overflow)) {
            TCGTemp ts = {.type=type, .base_type=type};
            temp_allocate_frame(&s, &ts);
            assert(!"frame overflow was not rejected");
        }
        /* Subdivided vector/I128 slots share one contiguous full-size object. */
        if (size > 4) {
            TCGTemp parts[8] = {0};
            initialize_frame(&s);
            s.current_frame_offset = s.frame_start + 1;
            for (unsigned p=0; p<size/4; p++) {
                parts[p].type=TCG_TYPE_I32; parts[p].base_type=type;
                parts[p].temp_subindex=p;
            }
            temp_allocate_frame(&s, &parts[size/4-1]);
            for (unsigned p=0; p<size/4; p++) {
                assert(parts[p].mem_allocated);
                assert(parts[p].mem_offset == parts[0].mem_offset + p*4);
                assert(slot_inside(start, low, bytes, parts[p].mem_offset, 4));
                checks++;
            }
        }
    }
    return 0;
}

int main(int argc, char **argv)
{
    baseline = argc > 1 && !strcmp(argv[1], "baseline");
    int result = check_execution_frame();
    printf("TCTI frame %s: %u checks, %u out-of-allocation slots. Offline memory contract only.\n",
           baseline ? "baseline reproduced" : "fixed", checks, rejected);
    return result;
}
