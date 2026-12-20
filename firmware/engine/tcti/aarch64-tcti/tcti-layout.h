/* SPDX-License-Identifier: MIT */
/* QEMU 11 layout constants consumed by the statically compiled gadgets. */
#ifndef TCTI_LAYOUT_H
#define TCTI_LAYOUT_H

#include "qemu/osdep.h"
#include "hw/core/cpu.h"
#include "exec/tlb-common.h"

/* QEMU inverts this array so low MMU indexes are near env. */
#define TCTI_TLB_FAST_MMU_INDICES 6
#define TCTI_TLB_FAST_OFS(mmu_idx) \
    ((int)(offsetof(CPUNegativeOffsetState, \
                    tlb.f[NB_MMU_MODES - 1 - (mmu_idx)]) - \
           sizeof(CPUNegativeOffsetState)))
QEMU_BUILD_BUG_ON(TCTI_TLB_FAST_OFS(TCTI_TLB_FAST_MMU_INDICES - 1) < -512);

/* Non-4K guests use the MMU helpers; see tcti_fast_memop() in the target. */
#define TCTI_TLB_PAGE_BITS 12
#define TCTI_TLB_PAGE_MASK (~(uint64_t)0 << TCTI_TLB_PAGE_BITS)
#define TCTI_TLB_INDEX_SHIFT (TCTI_TLB_PAGE_BITS - CPU_TLB_ENTRY_BITS)

/* These two fields are fetched by one LDP. All remaining offsets are operands
 * of the generated asm, obtained from offsetof rather than duplicated here. */
QEMU_BUILD_BUG_ON(offsetof(CPUTLBDescFast, mask) != 0);
QEMU_BUILD_BUG_ON(offsetof(CPUTLBDescFast, table) != sizeof(uintptr_t));
QEMU_BUILD_BUG_ON(sizeof_field(CPUTLBEntry, addr_read) != sizeof(uint64_t));
QEMU_BUILD_BUG_ON(sizeof_field(CPUTLBEntry, addr_write) != sizeof(uint64_t));
QEMU_BUILD_BUG_ON(sizeof_field(CPUTLBEntry, addend) != sizeof(uint64_t));

#endif
