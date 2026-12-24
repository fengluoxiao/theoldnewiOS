/*
 * Authored AArch64 guest for the full-system QEMU virt probe.
 *
 * This file deliberately has no Apple firmware, kernel, key, trust-cache or
 * product input. This standalone EL1 probe tests CPU entry, RAM and one
 * synchronous exception without depending on Linux or a guest bootloader.
 *
 * Machine contract:
 *   x0/x1 semihost call ABI: x0=operation, x1=pointer, HLT #0xf000
 *   SYS_WRITEC=3, SYS_EXIT=0x18, RAM visible at 0x40000000
 *   reset enters EL1 with MMU disabled; the guest initializes its own stack
 */
        .arch armv8-a
        .text
        .align  7
        .global _start
        .type   _start, %function

        .equ SYS_WRITEC,       3
        .equ SYS_EXIT,         0x18
        .equ ADP_STOPPED_APPLICATION_EXIT, 0x20026
_start:
        /* -kernel with a bare ELF sets PC, but provides no guest stack. */
        msr     SPSel, #1
        adrp    x9, .Lstack_top
        add     x9, x9, :lo12:.Lstack_top
        mov     sp, x9
        mrs     x9, CurrentEL
        cmp     x9, #4
        b.ne    .Lfail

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

        /* C: synchronous exception reached the current-EL, SPx vector,
         * decoded the expected SVC instruction and returned via ERET. */
        adrp    x5, .Lvector
        add     x5, x5, :lo12:.Lvector
        msr     VBAR_EL1, x5
        isb
        mov     w6, wzr
        svc     #0x47
        cmp     w6, #1
        b.ne    .Lfail
        mov     w0, #'C'
        bl      .Lputc

        /* Send one authored BEGIN -> UPDATE -> END through QEMU's real
         * virtio-mmio multitouch input path. D is emitted only after the
         * guest verifies every input event in the writable used ring. */
        bl      onios_probe_touch
        cbnz    w0, .Lfail
        mov     w0, #'D'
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
        adrp    x1, .Lexit_failed
        add     x1, x1, :lo12:.Lexit_failed
        mov     x0, #SYS_EXIT
        hlt     #0xf000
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

.Lsvc:
        mrs     x6, ESR_EL1
        lsr     x7, x6, #26
        cmp     x7, #0x15        // AArch64 SVC
        b.ne    .Lfail
        and     w6, w6, #0xffff
        cmp     w6, #0x47
        b.ne    .Lfail
        mov     w6, #1
        eret

        .balign 2048
.Lvector:
        .rept   4               // current EL with SP_EL0, offsets 0x000..0x180
        b       .Lfail
        .balign 128
        .endr
        b       .Lsvc           // current EL with SP_ELx, synchronous, offset 0x200
        .balign 128
        .rept   11
        b       .Lfail
        .balign 128
        .endr

        .data
        .align  4
.Ldata:
        .word   0x13579bdf

        .section .rodata,"a",%progbits
        .balign 8
.Lexit:
        .quad   ADP_STOPPED_APPLICATION_EXIT
        .quad   0
.Lexit_failed:
        .quad   ADP_STOPPED_APPLICATION_EXIT
        .quad   1

        .bss
        .balign 16
.Lstack:
        .space  0x4000
.Lstack_top:

#include "firmware-arm64-touch.inc"
