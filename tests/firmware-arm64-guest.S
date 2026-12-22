/*
 * Authored AArch64 guest contract for the future full-system M0 probe.
 *
 * This file deliberately has no Apple firmware, kernel, key, trust-cache or
 * product input. It is a standalone EL1/EL0 smoke ROM for an AArch64 machine
 * model that does not exist in the current arm-softmmu frame probe yet.
 *
 * Required future machine contract:
 *   x0/x1 semihost call ABI: x0=operation, x1=pointer, HLT #0xf000
 *   SYS_WRITEC=3, SYS_EXIT=0x18, RAM visible at RAM_BASE
 *   reset enters EL1 with MMU disabled and RAM writable
 */
        .arch armv8-a
        .text
        .align  7
        .global _start
        .type   _start, %function

        .equ SYS_WRITEC,       3
        .equ SYS_EXIT,         0x18
        .equ ADP_STOPPED_APPLICATION_EXIT, 0x20026
        .equ RAM_BASE,         0x40000000
        .equ DATA_BASE,        (RAM_BASE + 0x1000)
        .equ USER_VA,          0x0000000040000000
        .equ USER_PA,          0x0000000040010000
        .equ PAGE_SIZE,        0x4000          // 16 KiB translation granule

_start:
        /* A: authored AArch64 instructions reached the guest entry point. */
        mov     w0, #'A'
        bl      .Lputc

        /* B: ordinary guest RAM read/write, before enabling the MMU. */
        adrp    x2, .Ldata
        add     x2, x2, :lo12:.Ldata
        ldr     w3, [x2]
        add     w3, w3, #1
        str     w3, [x2]
        ldr     w4, [x2]
        cmp     w4, w3
        b.ne    .Lfail
        mov     w0, #'B'
        bl      .Lputc

        /* C: the future host must expose a real EL1 exception vector and a
         * data-abort path. The current probe intentionally stops before this
         * instruction can be executed because it has no AArch64 machine. */
        adrp    x5, .Lvector
        add     x5, x5, :lo12:.Lvector
        msr     VBAR_EL1, x5
        isb
        mov     w0, #'C'
        bl      .Lputc

        /* A64 SYS_EXIT takes a two-word parameter block. */
        adrp    x1, .Lexit
        add     x1, x1, :lo12:.Lexit
        mov     x0, #SYS_EXIT
        hlt     #0xf000
        b       .Lhalt

.Lfail:
        mov     w0, #'!'
        bl      .Lputc
.Lhalt:
        wfe
        b       .Lhalt

.Lputc:
        sub     sp, sp, #16
        strb    w0, [sp]
        mov     x1, sp
        mov     x0, #SYS_WRITEC
        hlt     #0xf000
        add     sp, sp, #16
        ret

        .align  7
.Lvector:
        b       .Lvector
        .space  0x1fc

        .align  4
.Ldata:
        .word   0x13579bdf

        .align  3
.Lexit:
        .quad   ADP_STOPPED_APPLICATION_EXIT
        .quad   0
