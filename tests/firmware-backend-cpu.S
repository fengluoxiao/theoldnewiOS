@ Generic ARMv6k CPU/backend fixture for the native TCI/TCTI comparison harness.
@ It runs as a bootrom at address zero on both iPod touch 2G (ARM1176) and
@ iPad1 (Cortex-A8), uses only deterministic RAM and semihosting, and executes
@ no Apple firmware or protected guest component. Each check prints a lowercase
@ letter on success, uppercase on failure, then E and exits via semihosting.
        .syntax unified
        .arch armv6k
        .fpu vfp
        .arm
        .text

        .equ DATA, RAM + 0x200
        .equ STACK, RAM + 0xf000

_start:
        b       .Lreset
        b       .Lreset
        b       .Lreset
        b       .Lreset
        b       .Lreset
        b       .Lreset
        b       .Lreset
        b       .Lreset

.Lreset:
        cpsid   aif
        ldr     sp, =STACK
        mov     r10, #0                  @ mismatch count
        @ Enable the architectural VFPv2 coprocessor on both supported boards.
        mrc     p15, 0, r0, c1, c0, 2
        orr     r0, r0, #0x00f00000
        mcr     p15, 0, r0, c1, c0, 2
        mov     r0, #0
        mcr     p15, 0, r0, c7, c5, 4    @ instruction synchronization barrier
        mov     r0, #0x40000000
        vmsr    fpexc, r0

        @ a: logical shifts at the 0/31 boundaries.
        mov     r0, #1
        mov     r1, #31
        mov     r0, r0, lsl r1
        ldr     r1, =0x80000000
        mov     r2, #'a'
        bl      .Lcheck
        ldr     r0, =0x80000000
        mov     r1, #31
        mov     r0, r0, lsr r1
        mov     r1, #1
        mov     r2, #'b'
        bl      .Lcheck

        @ c: arithmetic shift and rotate preserve sign/bit carry semantics.
        ldr     r0, =0x80000000
        mov     r1, #31
        mov     r0, r0, asr r1
        mvn     r1, #0
        mov     r2, #'c'
        bl      .Lcheck
        mov     r0, #1
        mov     r1, r0, ror #1
        ldr     r0, =0x80000000
        mov     r1, r0
        mov     r2, #'d'
        bl      .Lcheck

        @ e: add flags: 1 + 0xffffffff = 0 with Z and C set.
        mov     r0, #1
        mvn     r1, #0
        adds    r3, r0, r1
        mrs     r4, cpsr
        mov     r0, r3
        mov     r1, #0
        mov     r2, #'e'
        bl      .Lcheck
        mov     r0, r4
        and     r0, r0, #0xf0000000
        ldr     r1, =0x60000000
        mov     r2, #'f'
        bl      .Lcheck

        @ g: conditional execution selects only the equal arm.
        mov     r0, #7
        cmp     r0, #7
        moveq   r1, #0x55
        movne   r1, #0xaa
        mov     r0, r1
        mov     r1, #0x55
        mov     r2, #'g'
        bl      .Lcheck

        @ h/i/j/k: little-endian byte, signed byte, halfword and signed
        @ halfword loads from one deterministic guest word.
        ldr     r0, =0x80f17e3c
        ldr     r1, =DATA
        str     r0, [r1]
        ldrb    r0, [r1]
        mov     r2, #'h'
        mov     r1, #0x3c
        bl      .Lcheck
        ldr     r1, =DATA
        ldrsb   r0, [r1, #3]
        ldr     r1, =0xffffff80
        mov     r2, #'i'
        bl      .Lcheck
        ldr     r1, =DATA
        ldrh    r0, [r1, #2]
        ldr     r1, =0x80f1
        mov     r2, #'j'
        bl      .Lcheck
        ldr     r1, =DATA
        ldrsh   r0, [r1, #2]
        ldr     r1, =0xffff80f1
        mov     r2, #'k'
        bl      .Lcheck

        @ l: store byte/halfword and verify neighboring bytes are preserved.
        ldr     r1, =DATA
        ldr     r0, =0xaabbccdd
        str     r0, [r1]
        mov     r0, #0x12
        strb    r0, [r1, #1]
        ldr     r0, =0x7788
        strh    r0, [r1, #2]
        ldr     r0, [r1]
        ldr     r1, =0x778812dd
        mov     r2, #'l'
        bl      .Lcheck

        @ m: high virtual-address arithmetic remains modulo 2^32 without
        @ dereferencing the address (safe with MMU on or off).
        ldr     r0, =0xf0001000
        ldr     r1, =0xfffffff0
        add     r0, r0, r1
        ldr     r1, =0xf0000ff0
        mov     r2, #'m'
        bl      .Lcheck

        @ n: ARM-to-Thumb interworking preserves the return path and result.
        mov     r0, #5
        ldr     r3, =.Lthumb_add
        blx     r3
        mov     r1, #12
        mov     r2, #'n'
        bl      .Lcheck

        @ o: a register-overlap ALU chain has an independent oracle.
        mov     r0, #3
        add     r0, r0, r0, lsl #2       @ 15
        eor     r0, r0, #0x0f            @ 0
        mov     r1, #0
        mov     r2, #'o'
        bl      .Lcheck

        @ p: explicit condition false arm and compare flags.
        mov     r0, #4
        cmp     r0, #5
        moveq   r1, #0x11
        movne   r1, #0x22
        mov     r0, r1
        mov     r1, #0x22
        mov     r2, #'p'
        bl      .Lcheck

        @ q-u: register shifts use the low eight bits of the amount, with
        @ zero results for LSL amounts >=32. Only 256 wraps to amount zero.
        mov     r0, #1
        mov     r1, #0
        mov     r0, r0, lsl r1
        mov     r1, #1
        mov     r2, #'q'
        bl      .Lcheck
        mov     r0, #1
        mov     r1, #32
        mov     r0, r0, lsl r1
        mov     r1, #0
        mov     r2, #'r'
        bl      .Lcheck
        mov     r0, #1
        mov     r1, #33
        mov     r0, r0, lsl r1
        mov     r1, #0
        mov     r2, #'s'
        bl      .Lcheck
        mov     r0, #1
        mov     r1, #255
        mov     r0, r0, lsl r1
        mov     r1, #0
        mov     r2, #'t'
        bl      .Lcheck
        mov     r0, #1
        mov     r1, #256
        mov     r0, r0, lsl r1
        mov     r1, #1
        mov     r2, #'u'
        bl      .Lcheck

        @ v/w/x/y: signed overflow, ADC and SBC carry conventions.
        ldr     r0, =0x7fffffff
        mov     r1, #1
        adds    r2, r0, r1
        mrs     r4, cpsr
        mov     r0, r2
        ldr     r1, =0x80000000
        mov     r2, #'v'
        bl      .Lcheck
        mov     r0, r4
        and     r0, r0, #0xf0000000
        ldr     r1, =0x90000000
        mov     r2, #'w'
        bl      .Lcheck
        mvn     r0, #0
        adds    r0, r0, #1
        mov     r1, #5
        adc     r0, r1, #0
        mov     r1, #6
        mov     r2, #'x'
        bl      .Lcheck
        mov     r0, #8
        cmp     r0, r0
        sbc     r0, r0, #3
        mov     r1, #5
        mov     r2, #'y'
        bl      .Lcheck

        @ z/z/z: independent VFPv2 arithmetic, compare/NZCV transfer and
        @ exact integer/float conversion (distinct checks share one letter).
        ldr     r0, =0x3f800000
        vmov    s0, r0
        ldr     r0, =0x40000000
        vmov    s1, r0
        vadd.f32 s2, s0, s1
        vmov    r0, s2
        ldr     r1, =0x40400000
        mov     r2, #'z'
        bl      .Lcheck
        vcmp.f32 s0, s1
        vmrs    APSR_nzcv, fpscr
        mrs     r0, cpsr
        and     r0, r0, #0xf0000000
        ldr     r1, =0x80000000
        mov     r2, #'z'
        bl      .Lcheck
        mov     r0, #23
        vmov    s3, r0
        vcvt.f32.s32 s3, s3
        vcvt.s32.f32 s4, s3
        vmov    r0, s4
        mov     r1, #23
        mov     r2, #'z'
        bl      .Lcheck

        mov     r0, #'E'
        bl      .Lputc
        mov     r0, #0x18                @ SYS_EXIT
        ldr     r1, =0x20026             @ ADP_Stopped_ApplicationExit
        svc     0x123456
        b       .

@ r0=actual, r1=expected, r2=lowercase check letter.
.Lcheck:
        cmp     r0, r1
        subne   r2, r2, #0x20
        addne   r10, r10, #1
        mov     r0, r2
.Lputc:
        push    {r0, r1, r2, r3, r12, lr}
        mov     r1, sp
        mov     r0, #3                  @ SYS_WRITEC
        svc     0x123456
        pop     {r0, r1, r2, r3, r12, pc}

        .thumb
        .thumb_func
.Lthumb_add:
        adds    r0, r0, #7
        bx      lr
        .arm
        .ltorg
