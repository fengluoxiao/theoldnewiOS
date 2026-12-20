/* GPL-2.0-or-later. Host AArch64 helper ABI contract; no guest is executed. */
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#if !defined(__aarch64__) || !defined(__APPLE__)
#error This native gadget test requires an Apple AArch64 host.
#endif

#include TCTI_CALL_GADGET_INCLUDE

_Static_assert(TCTI_CALL_ARG_COUNT == 8,
               "TCTI helper arguments must load exactly AAPCS64 x0-x7");

_Static_assert(sizeof(unsigned __int128) == 16, "AAPCS64 i128 return is required");

volatile uint64_t call_args[8];
volatile uint64_t call_output[5];
volatile uint64_t call_return;
volatile uint64_t call_stream[2];
static volatile uintptr_t helper_stack_alignment;

static __attribute__((noinline)) uint64_t helper_seven(uint64_t a0, uint64_t a1,
        uint64_t a2, uint64_t a3, uint64_t a4, uint64_t a5, uint64_t a6)
{
    uintptr_t stack;
    __asm__ volatile("mov %0, sp" : "=r"(stack));
    helper_stack_alignment = stack & 15;
    __asm__ volatile("mov x14, #0xdead\nmov x15, #0xbeef" ::: "x14", "x15");
    return a0 + 3 * a1 + 5 * a2 + 7 * a3 + 11 * a4 + 13 * a5 + 17 * a6;
}

/* Seven logical arguments occupy all eight physical GPR slots: the i128 is
 * passed in x0/x1, followed by six scalar parameters in x2-x7. */
static __attribute__((noinline)) unsigned __int128 helper_seven_wide(
        unsigned __int128 wide, uint64_t a1, uint64_t a2, uint64_t a3,
        uint64_t a4, uint64_t a5, uint64_t a6)
{
    uintptr_t stack;
    __asm__ volatile("mov %0, sp" : "=r"(stack));
    helper_stack_alignment = stack & 15;
    __asm__ volatile("mov x14, #0xdead\nmov x15, #0xbeef" ::: "x14", "x15");
    uint64_t lo = (uint64_t)wide;
    uint64_t hi = (uint64_t)(wide >> 64);
    lo += a1 + 3 * a2 + 5 * a3 + 7 * a4 + 11 * a5 + 13 * a6;
    hi ^= (a1 << 1) ^ (a2 << 2) ^ (a3 << 3) ^
          (a4 << 4) ^ (a5 << 5) ^ (a6 << 6);
    return ((unsigned __int128)hi << 64) | lo;
}

static __attribute__((naked, noinline)) void capture_call_result(void)
{
    __asm__(
        "str x0, [x20]\n"
        "str x1, [x20, #8]\n"
        "str x14, [x20, #16]\n"
        "str x15, [x20, #24]\n"
        "str x28, [x20, #32]\n"
        "ret\n");
}

/* Build a real TCTI stream around the extracted production gadget. The test
 * arguments live in x0-x7 exactly as QEMU's target allocator arranges them. */
static __attribute__((naked, noinline)) void run_call_stream(void)
{
    __asm__(
        "stp x19, x20, [sp, #-16]!\n"
        "stp x21, x22, [sp, #-16]!\n"
        "stp x23, x24, [sp, #-16]!\n"
        "stp x25, x26, [sp, #-16]!\n"
        "stp x27, x28, [sp, #-16]!\n"
        "stp x29, x30, [sp, #-16]!\n"
        "adrp x19, _call_args@PAGE\n"
        "add x19, x19, _call_args@PAGEOFF\n"
        "adrp x20, _call_output@PAGE\n"
        "add x20, x20, _call_output@PAGEOFF\n"
        "adrp x25, _call_return@PAGE\n"
        "add x25, x25, _call_return@PAGEOFF\n"
        "adrp x28, _call_stream@PAGE\n"
        "add x28, x28, _call_stream@PAGEOFF\n"
        "mov x14, #0x1414\n"
        "mov x15, #0x1515\n"
        TCTI_CALL_ARG_SETUP
        "adr x30, 1f\n"
        "b _gadget_call\n"
        "1:\n"
        "ldp x29, x30, [sp], #16\n"
        "ldp x27, x28, [sp], #16\n"
        "ldp x25, x26, [sp], #16\n"
        "ldp x23, x24, [sp], #16\n"
        "ldp x21, x22, [sp], #16\n"
        "ldp x19, x20, [sp], #16\n"
        "ret\n");
}

static void run_helper(uintptr_t helper, const uint64_t args[8])
{
    for (unsigned i = 0; i < 8; i++) call_args[i] = args[i];
    for (unsigned i = 0; i < 5; i++) call_output[i] = 0;
    helper_stack_alignment = UINTPTR_MAX;
    call_return = 0;
    call_stream[0] = (uint64_t)helper;
    call_stream[1] = (uint64_t)(uintptr_t)capture_call_result;
    run_call_stream();
    if (call_return != (uint64_t)(uintptr_t)&call_stream[1]) {
        fprintf(stderr, "call gadget saved unexpected continuation: %016" PRIx64 "\n", call_return);
        abort();
    }
    if (helper_stack_alignment || call_output[2] != UINT64_C(0x1414) ||
        call_output[3] != UINT64_C(0x1515) ||
        call_output[4] != (uint64_t)(uintptr_t)&call_stream[2]) {
        fputs("call gadget corrupted its saved state, stream or stack alignment\n", stderr);
        abort();
    }
}

int main(void)
{
    const uint64_t args7[8] = {
        11, 13, 17, 19, 23, 29, 31, 0,
    };
    const uint64_t argsWide[8] = {
        UINT64_C(0x0123456789abcdef), UINT64_C(0xfedcba9876543210),
        11, 13, 17, 19, 23, 29,
    };
    uint64_t expected7 = 11 + 3 * 13 + 5 * 17 + 7 * 19 + 11 * 23 + 13 * 29 + 17 * 31;
    run_helper((uintptr_t)helper_seven, args7);
    if (call_output[0] != expected7) {
        fprintf(stderr, "7-argument helper: got=%" PRIu64 " expected=%" PRIu64 "\n",
                call_output[0], expected7);
        return 1;
    }

    uint64_t expectedWideLo = argsWide[0] + argsWide[2] + 3 * argsWide[3] +
            5 * argsWide[4] + 7 * argsWide[5] + 11 * argsWide[6] + 13 * argsWide[7];
    uint64_t expectedWideHi = argsWide[1] ^ (argsWide[2] << 1) ^ (argsWide[3] << 2) ^
            (argsWide[4] << 3) ^ (argsWide[5] << 4) ^ (argsWide[6] << 5) ^
            (argsWide[7] << 6);
    run_helper((uintptr_t)helper_seven_wide, argsWide);
    if (call_output[0] != expectedWideLo || call_output[1] != expectedWideHi) {
        fprintf(stderr, "7-logical/8-physical/i128 helper: got=%016" PRIx64 "/%016" PRIx64
                " expected=%016" PRIx64 "/%016" PRIx64 "\n",
                call_output[0], call_output[1], expectedWideLo, expectedWideHi);
        return 1;
    }

    puts("TCTI host call gadget: x0-x7, 7 declared args and i128 x0/x1 return pass; guest execution=false");
    return 0;
}
