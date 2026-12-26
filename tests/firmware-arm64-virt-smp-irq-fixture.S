/*
 * Developer-authored bare ELF for QEMU virt,virtualization=off,gic-version=2
 * with -cpu max -smp 2. RAM/entry 0x40000000. No external guest images.
 * PSCI CPU_ON starts Aff0=1. WFI is executed with PSTATE.I set; after each
 * wake the guest checks the GIC pending ID before unmasking IRQ. An actual
 * EL1 IRQ vector must acknowledge and complete SGI1 and each core's PPI27.
 */
        .arch armv8-a
        .text
        .global _start
        .type   _start, %function

        .equ GICD,             0x08000000
        .equ GICC,             0x08010000
        .equ GICD_ISENABLER0,  0x100
        .equ GICD_IPRIORITYR,  0x400
        .equ GICD_SGIR,        0xf00
        .equ GICC_PMR,         0x004
        .equ GICC_IAR,         0x00c
        .equ GICC_EOIR,        0x010
        .equ GICC_HPPIR,       0x018
        .equ SGI,              1
        .equ VTIMER,           27
        .equ PSCI_CPU_ON64,    0xc4000003
        .equ SYS_WRITEC,       3
        .equ SYS_EXIT,         0x18
        .equ ADP_STOPPED_APPLICATION_EXIT, 0x20026

        .macro addr reg, sym
        adrp    \reg, \sym
        add     \reg, \reg, :lo12:\sym
        .endm

        .macro expect_one sym
        addr    x0, \sym
        bl      .Lexpect_one
        .endm

_start:
        mov     x19, #0
        msr     SPSel, #1
        addr    x0, .Lstack0_top
        mov     sp, x0
        bl      .Lsetup_cpu
        mov     x0, #GICD
        mov     w1, #1
        str     w1, [x0]                   // shared distributor control
        dsb     sy

        movz    w0, #(PSCI_CPU_ON64 & 0xffff)
        movk    w0, #(PSCI_CPU_ON64 >> 16), lsl #16
        mov     x1, #1                      // target MPIDR Aff0
        addr    x2, .Lsecondary
        mov     x3, #1                      // CPU1 verifies the context
        hvc     #0
        cmn     w0, #2                      // PSCI_INVALID_PARAMS: absent CPU1
        b.eq    .Lmissing_secondary
        cbnz    w0, .Lfail

        expect_one .Lsecondary_ready
        /* Give CPU1 time to enter WFI after publishing readiness. IRQ stays
         * masked until CPU1 returns from WFI and observes the pending SGI. */
        mrs     x0, CNTFRQ_EL0
        mov     x1, #100
        udiv    x0, x0, x1                  // 10 ms in guest counter ticks
        mrs     x1, CNTVCT_EL0
1:      mrs     x2, CNTVCT_EL0
        sub     x2, x2, x1
        cmp     x2, x0
        b.lo    1b
        mov     x0, #GICD
        movz    w1, #SGI
        movk    w1, #2, lsl #16            // target-list bit 1, no filter
        str     w1, [x0, #GICD_SGIR]
        dsb     sy

        bl      .Lprove_local_timer
        expect_one .Lsecondary_done
        expect_one .Lsgi_count
        expect_one .Ltimer0_count
        expect_one .Ltimer1_count

        addr    x6, .Lpass_text
        addr    x7, .Lexit_success
        b       .Lprint_exit
.Lmissing_secondary:
        addr    x6, .Lcontrol_text
        addr    x7, .Lexit_failure
.Lprint_exit:
2:      ldrb    w2, [x6], #1
        cbz     w2, 3f
        bl      .Lputc
        b       2b
3:      mov     x1, x7
        b       .Lexit

.Lsecondary:
        mov     x19, #1
        msr     SPSel, #1
        addr    x1, .Lstack1_top
        mov     sp, x1
        cmp     x0, #1
        b.ne    .Lfail
        bl      .Lsetup_cpu

        addr    x0, .Lsecondary_ready
        mov     x1, #1
        stlr    x1, [x0]
        mov     w0, #SGI
        bl      .Lwfi_pending
        expect_one .Lsgi_count

        bl      .Lprove_local_timer
        addr    x0, .Lsecondary_done
        mov     x1, #1
        stlr    x1, [x0]
        b       .Lhalt

.Lsetup_cpu:
        msr     DAIFSet, #0xf
        mrs     x0, CurrentEL
        cmp     x0, #4                     // EL1
        b.ne    .Lfail
        mrs     x0, MPIDR_EL1
        and     x0, x0, #0xffffff
        cmp     x0, x19
        b.ne    .Lfail
        addr    x0, .Lvectors
        msr     VBAR_EL1, x0
        msr     CNTV_CTL_EL0, xzr

        mov     x0, #GICD
        mov     w1, #0x80
        strb    w1, [x0, #(GICD_IPRIORITYR + SGI)]
        strb    w1, [x0, #(GICD_IPRIORITYR + VTIMER)]
        mov     w1, #(1 << SGI)              // banked SGI1 enable
        str     w1, [x0, #GICD_ISENABLER0]
        mov     w1, #(1 << VTIMER)
        str     w1, [x0, #GICD_ISENABLER0] // banked virtual-timer PPI
        movz    x0, #(GICC >> 16), lsl #16
        mov     w1, #0xff
        str     w1, [x0, #GICC_PMR]
        mov     w1, #1
        str     w1, [x0]                   // local CPU interface control
        dsb     sy
        isb
        ret

.Lprove_local_timer:
        stp     x29, x30, [sp, #-16]!
        msr     DAIFSet, #2
        mrs     x0, CNTFRQ_EL0
        mov     x1, #10
        udiv    x0, x0, x1                  // 100 ms, local timer only
        cbz     x0, .Lfail
        mrs     x1, CNTVCT_EL0
        add     x0, x0, x1
        msr     CNTV_CVAL_EL0, x0
        mov     x0, #1
        msr     CNTV_CTL_EL0, x0
        isb
        mrs     x0, CNTV_CTL_EL0
        tbnz    x0, #2, .Lfail             // already expired before WFI
        mov     w0, #VTIMER
        bl      .Lwfi_pending
        addr    x0, .Ltimer0_count
        add     x0, x0, x19, lsl #3
        bl      .Lexpect_one
        ldp     x29, x30, [sp], #16
        ret

/* w0 is the sole expected INTID. No vector can run until WFI returns. */
.Lwfi_pending:
        movz    x1, #(GICC >> 16), lsl #16
4:      dsb     sy
        wfi
        ldr     w2, [x1, #GICC_HPPIR]
        and     w2, w2, #0x3ff
        cmp     w2, #1023                   // a spurious wake may be retried
        b.eq    4b
        cmp     w2, w0
        b.ne    .Lfail
        msr     DAIFClr, #2
        isb
        ret

/* Acquire a guest record, reject duplicates, and bound active waits to 5 s.
 * The host must also time out a CPU parked in WFI with no interrupt. */
.Lexpect_one:
        mrs     x1, CNTVCT_EL0
        mrs     x2, CNTFRQ_EL0
        mov     x3, #5
        mul     x2, x2, x3
        addr    x4, .Lfailure
5:      ldar    x3, [x4]
        cbnz    x3, .Lfail
        ldar    x3, [x0]
        cbnz    x3, 6f
        mrs     x3, CNTVCT_EL0
        sub     x3, x3, x1
        cmp     x3, x2
        b.lo    5b
        b       .Lfail
6:      cmp     x3, #1
        b.ne    .Lfail
        ret

.Lirq:
        stp     x9, x10, [sp, #-48]!
        stp     x11, x12, [sp, #16]
        stp     x13, x14, [sp, #32]
        movz    x9, #(GICC >> 16), lsl #16
        ldr     w10, [x9, #GICC_IAR]
        and     w11, w10, #0x3ff
        cmp     w11, #VTIMER
        b.eq    .Ltimer_irq
        cbz     x19, .Lfail                // no SGI should reach CPU0
        cmp     w10, #SGI                   // SGI1, sender CPU interface 0
        b.ne    .Lfail
        addr    x12, .Lsgi_count
        b       .Lirq_complete
.Ltimer_irq:
        mrs     x13, CNTV_CTL_EL0
        tbz     x13, #2, .Lfail             // the local timer must be pending
        msr     CNTV_CTL_EL0, xzr
        isb
        addr    x12, .Ltimer0_count
        add     x12, x12, x19, lsl #3
.Lirq_complete:
        str     w10, [x9, #GICC_EOIR]       // preserve the IAR source field
        dsb     sy
        ldr     x13, [x12]
        add     x13, x13, #1
        stlr    x13, [x12]
        ldp     x13, x14, [sp, #32]
        ldp     x11, x12, [sp, #16]
        ldp     x9, x10, [sp], #48
        eret

.Lfail:
        msr     DAIFSet, #0xf
        cbz     x19, .Lprimary_fail
        addr    x0, .Lfailure
        mov     x1, #1
        stlr    x1, [x0]
        b       .Lhalt
.Lprimary_fail:
        mov     w2, #'!'
        bl      .Lputc
        addr    x1, .Lexit_failure
.Lexit:
        mov     x0, #SYS_EXIT
        hlt     #0xf000
.Lhalt:
        wfe
        b       .Lhalt
.Lputc:
        sub     sp, sp, #16
        strb    w2, [sp]
        mov     x1, sp
        mov     x0, #SYS_WRITEC
        hlt     #0xf000
        add     sp, sp, #16
        ret

        .balign 2048
.Lvectors:
        .rept   5
        b       .Lfail
        .balign 128
        .endr
        b       .Lirq                      // current EL, SPx, offset 0x280
        .balign 128
        .rept   10
        b       .Lfail
        .balign 128
        .endr

        .section .rodata,"a",%progbits
.Lpass_text:
        .asciz  "SMP-IRQ PASS: SGI1 0->1; VTIMER27 CPU0=1 CPU1=1; WFI returned\n"
.Lcontrol_text:
        .asciz  "SMP-IRQ CONTROL: PSCI CPU1 unavailable\n"
        .balign 8
.Lexit_success:
        .quad   ADP_STOPPED_APPLICATION_EXIT, 0
.Lexit_failure:
        .quad   ADP_STOPPED_APPLICATION_EXIT, 1

        .bss
        .balign 16
.Lsecondary_ready: .zero 8
.Lsecondary_done:  .zero 8
.Lsgi_count:       .zero 8
.Ltimer0_count:    .zero 8
.Ltimer1_count:    .zero 8
.Lfailure:         .zero 8
        .space  0x4000
.Lstack0_top:
        .space  0x4000
.Lstack1_top:
