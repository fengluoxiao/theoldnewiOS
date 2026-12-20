/* Execute generated host gadgets with a synthetic TLB; no guest is run. */
#include <inttypes.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if !defined(__aarch64__)
#error The production memory gadget oracle requires native Apple AArch64.
#endif
typedef void (*Gadget)(void);
typedef struct MemoryCase {
    const char *name;
    unsigned store, bytes, is_signed, width, alias, aligned, slow, mmu;
    Gadget operation, load_value, load_address, save_value;
} MemoryCase;
typedef struct CPUTLBEntry {
    uintptr_t addr_read, addr_write, addr_code, addend;
} CPUTLBEntry;
typedef struct CPUTLBDescFast { uintptr_t mask; CPUTLBEntry *table; } CPUTLBDescFast;
typedef struct MockCPU { CPUTLBDescFast tlb[6]; uint64_t output; } MockCPU;
#define TCTI_TLB_FAST_OFS(index) ((int)(offsetof(MockCPU, tlb[index]) - offsetof(MockCPU, output)))
#define TCTI_TLB_INDEX_SHIFT 7
#define TCTI_TLB_PAGE_MASK (~UINT64_C(0) << 12)

static unsigned char memory[8192];
static const MemoryCase *active;
static uintptr_t expected_env, helper_env, helper_address, helper_return;
static uint64_t helper_value;
static uint32_t helper_oi;
static unsigned helper_calls;

static uint64_t helper_load(void *env, uint64_t address, uint32_t oi, uintptr_t retaddr)
{
    helper_calls++; helper_env = (uintptr_t)env; helper_address = address;
    helper_oi = oi; helper_return = retaddr;
    uint64_t value = 0;
    for (unsigned i = 0; i < active->bytes; i++)
        value |= (uint64_t)memory[address - 0x1000 + i] << (8 * i);
    if (active->is_signed && active->bytes < 8 &&
            (value & (UINT64_C(1) << (active->bytes * 8 - 1))))
        value |= UINT64_MAX << (active->bytes * 8);
    __asm__ volatile("mov x14, #0x5a5a\nmov x15, #0xa5a5\n" : : : "x14", "x15");
    return value;
}
#define LOAD_HELPER(name) \
    uint64_t name(void *env, uint64_t address, uint32_t oi, uintptr_t retaddr) \
    { return helper_load(env, address, oi, retaddr); }
LOAD_HELPER(helper_ldub_mmu)
LOAD_HELPER(helper_ldsb_mmu)
LOAD_HELPER(helper_lduw_mmu)
LOAD_HELPER(helper_ldsw_mmu)
LOAD_HELPER(helper_ldul_mmu)
LOAD_HELPER(helper_ldsl_mmu)
LOAD_HELPER(helper_ldq_mmu)

static void helper_store(void *env, uint64_t address, uint64_t value, uint32_t oi, uintptr_t retaddr)
{
    helper_calls++; helper_env = (uintptr_t)env; helper_address = address;
    helper_value = value; helper_oi = oi; helper_return = retaddr;
    for (unsigned i = 0; i < active->bytes; i++)
        memory[address - 0x1000 + i] = (unsigned char)(value >> (8 * i));
    __asm__ volatile("mov x14, #0x5a5a\nmov x15, #0xa5a5\n" : : : "x14", "x15");
}
#define STORE_HELPER(name) \
    void name(void *env, uint64_t address, uint64_t value, uint32_t oi, uintptr_t retaddr) \
    { helper_store(env, address, value, oi, retaddr); }
STORE_HELPER(helper_stb_mmu)
STORE_HELPER(helper_stw_mmu)
STORE_HELPER(helper_stl_mmu)
STORE_HELPER(helper_stq_mmu)

#include TCTI_MEMORY_GENERATED

__attribute__((noinline))
static uint64_t execute(const uintptr_t *stream, uint64_t *env)
{
    uintptr_t return_pc = 0, return_pc_address = (uintptr_t)&return_pc;
    uint64_t result;
    __asm__ volatile(
        "ldr x14, %[environment]\n"
        "ldr x15, %[environment]\n"
        "ldr x25, %[return_pc]\n"
        "ldr x28, %[stream]\n"
        "ldr x27, [x28], #8\n"
        "blr x27\n"
        "str x0, %[result]\n"
        : [result] "=m"(result)
        : [environment] "m"(env), [return_pc] "m"(return_pc_address), [stream] "m"(stream)
        : "x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7",
          "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15",
          "x16", "x17", "x24", "x25", "x26", "x27", "x28", "x30", "cc", "memory");
    return result;
}

int main(void)
{
    static const uint64_t addresses[] = {0x1100, 0x1101, 0x1102, 0x1103,
        0x1ff8, 0x1ffc, 0x1ffe, 0x1fff, 0x2000};
    uint64_t checks = 0;
    for (size_t index = 0; index < sizeof(memory_cases) / sizeof(memory_cases[0]); index++) {
        active = &memory_cases[index];
        for (size_t a = 0; a < sizeof(addresses) / sizeof(addresses[0]); a++) {
            for (unsigned invalidate = 0; invalidate < 2; invalidate++) {
                MockCPU cpu = {0}; CPUTLBEntry entries[6];
                for (unsigned m = 0; m < 6; m++) {
                    entries[m] = (CPUTLBEntry){UINT64_MAX, UINT64_MAX, UINT64_MAX,
                        (uintptr_t)memory - 0x1000};
                    cpu.tlb[m] = (CPUTLBDescFast){0, &entries[m]};
                }
                if (!invalidate) {
                    entries[active->mmu].addr_read = 0x1000;
                    entries[active->mmu].addr_write = 0x1000;
                }
                for (size_t i = 0; i < sizeof(memory); i++) memory[i] = (unsigned char)(i * 13 + 0x81);
                uint64_t address = addresses[a], value = active->alias ? address : UINT64_C(0xFEDCBA9876543281);
                if (active->width == 32) value = (uint32_t)value;
                uint64_t expected = 0;
                for (unsigned byte = 0; byte < active->bytes; byte++)
                    expected |= (uint64_t)memory[address - 0x1000 + byte] << (8 * byte);
                if (active->is_signed && active->bytes < 8 &&
                        (expected & (UINT64_C(1) << (active->bytes * 8 - 1))))
                    expected |= UINT64_MAX << (active->bytes * 8);
                if (active->width == 32) expected = (uint32_t)expected;
                helper_calls = 0; helper_env = helper_address = helper_return = 0;
                helper_oi = 0; helper_value = 0; expected_env = (uintptr_t)&cpu.output;
                uintptr_t stream[] = {(uintptr_t)active->load_value, value,
                    (uintptr_t)active->load_address, address, (uintptr_t)active->operation,
                    UINT32_C(0xA5C3), (uintptr_t)active->save_value, 0, (uintptr_t)gadget_exit_tb, 0};
                unsigned miss = active->slow || invalidate ||
                    (active->aligned ? (((address & TCTI_TLB_PAGE_MASK) != 0x1000) ||
                                         ((address & (active->bytes - 1)) != 0)) :
                     (((address + active->bytes - 1) & TCTI_TLB_PAGE_MASK) != 0x1000));
                unsigned alignment_fault = active->aligned &&
                    (address & (active->bytes - 1)) != 0;
                if (execute(stream, &cpu.output)) return 1;
                if (helper_calls != miss || (miss &&
                        (helper_env != expected_env || helper_address != address ||
                         helper_oi != UINT32_C(0xA5C3) || helper_return != (uintptr_t)&stream[6] ||
                         (active->store && helper_value != value)))) {
                    fprintf(stderr, "%s address=%04" PRIx64 " helper args/dispatch mismatch miss=%u calls=%u\n",
                            active->name, address, miss, helper_calls);
                    return 2;
                }
                if (alignment_fault) {
                    /* The standalone helper models dispatch/arguments only;
                     * QEMU's real helper raises the guest alignment fault. */
                    checks++;
                    continue;
                } else if (active->store) {
                    for (unsigned byte = 0; byte < active->bytes; byte++)
                        if (memory[address - 0x1000 + byte] != (unsigned char)(value >> (8 * byte))) return 3;
                } else if (cpu.output != expected) {
                    fprintf(stderr, "%s address=%04" PRIx64 " got=%016" PRIx64 " expected=%016" PRIx64 "\n",
                            active->name, address, cpu.output, expected);
                    return 4;
                }
                checks++;
            }
        }
    }
    printf("TCTI native memory mechanics passed: %" PRIu64
           " size/width/alias/MMU/alignment/page-crossing/helper-return cases; guest execution=false.\n", checks);
    return 0;
}
