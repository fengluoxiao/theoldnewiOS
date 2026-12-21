/* GPL-2.0-or-later. Authored ARMv6 guest-services -> EAGL -> LCD fixture.
 * No Apple firmware, injected shim, guest package, keys, or boot preparation.
 * The guest talks the pinned public 52-byte QEMU_CALL ABI directly. */
        .syntax unified
        .arch armv6k
        .arm
        .text
        .global _start

        .equ LCD,                     0x38900000
        .equ FB0,                     0x08010000
        .equ FB_STRIDE,               320*4
        .equ FB_WIDTH,                320
        .equ FB_HEIGHT,               480
        .equ QCALL,                   0x0800e000
        .equ SURFACE_ARGS,            0x0800e100
        .equ SVC_STACK,               0x0800f000
        .equ USER_STACK,              0x0800d000
        .equ QC_GLES,                 0x140
        .equ QC_GLES_PING,            0x141
        .equ QC_GLES_HELLO,           0x142
        .equ GUEST_GLES_PROTO,        1
        /* CRC from this pinned tree's gles-names.h. */
        .equ GLES_NAMES_VERSION,      0xf31a2b68
        .equ GLES_SLOT_CLEAR,         10
        .equ GLES_SLOT_CLEAR_COLOR,   12
        .equ GLES_SLOT_VIEWPORT,      335
        .equ GLES_SLOT_GET_ERROR,     102
        .equ GLES_OP_PRESENT_SURFACE, 0x1001
        .equ GLES_OP_DRAWABLE_STORAGE,0x1008
        .equ GLES_SURFACE_BGRA32,     0x42475241
        .equ GL_COLOR_BUFFER_BIT,     0x00004000
        .equ REPLY_SENTINEL,          0xdeadc0de

.macro GLES_PREP slot, argc, spill
        ldr     r0, =QC_GLES
        bl      .Lprepare_qcall
        ldr     r0, =\slot
        str     r0, [r7, #4]
        mov     r0, #\argc
        str     r0, [r7, #12]
        ldr     r0, =\spill
        str     r0, [r7, #16]
        mov     r0, #0
        str     r0, [r7, #8]            @ legacy context handle 0
.endm

.macro CHECK_REPLY expected
        ldr     r0, [r7, #36]           @ retval low
        ldr     r1, =\expected
        cmp     r0, r1
        bne     .Lfailure
        ldr     r0, [r7, #40]           @ retval high
        cmp     r0, #0
        bne     .Lfailure
        ldr     r0, [r7, #44]           @ error low
        cmp     r0, #0
        bne     .Lfailure
        ldr     r0, [r7, #48]           @ error high
        cmp     r0, #0
        bne     .Lfailure
.endm

/* Reset and exception vectors at the bootrom's address zero. */
_start:
        b       .Lreset
        b       .Lexception
        b       .Lexception
        b       .Lexception
        b       .Lexception
        b       .Lexception
        b       .Lexception
        b       .Lexception

.Lreset:
        cpsid   aif
        ldr     sp, =SVC_STACK
        ldr     r4, =LCD
        ldr     r0, =0x00200700
        str     r0, [r4, #0x20]
        ldr     r0, =FB0
        str     r0, [r4, #0x24]
        mov     r0, #FB_WIDTH
        str     r0, [r4, #0x28]
        ldr     r0, =0x014001e0
        str     r0, [r4, #0x30]
        mov     r0, #0x10
        str     r0, [r4, #0x04]
        bl      .Lwait_vblank

        /* Set a valid banked User/System stack, then exercise QEMU_CALL at PL0. */
        ldr     r0, =0x1df               @ System mode with A/I/F still masked
        msr     cpsr_c, r0
        ldr     sp, =USER_STACK
        ldr     r0, =0x1d0              @ User mode, A/I/F masked, ARM state
        msr     cpsr_c, r0
        /* Observe the state, rather than assuming the mode switch worked. */
        mrs     r0, cpsr
        and     r0, r0, #0x1f
        cmp     r0, #0x10
        bne     .Lfailure
        ldr     r0, =USER_STACK
        cmp     sp, r0
        bne     .Lfailure

        /* The PING magic distinguishes an answered trap from a silent no-op. */
        ldr     r0, =QC_GLES_PING
        bl      .Lprepare_qcall
        mcr     p15, 3, r7, c15, c15, 0
        CHECK_REPLY 0x6a17c0de
        mov     r0, #'P'
        bl      .Lputc

        /* Protocol 1 hello: offset=protocol, token=the pinned names CRC. */
        ldr     r0, =QC_GLES_HELLO
        bl      .Lprepare_qcall
        mov     r0, #GUEST_GLES_PROTO
        str     r0, [r7, #8]
        ldr     r0, =GLES_NAMES_VERSION
        str     r0, [r7, #16]
        mcr     p15, 3, r7, c15, c15, 0
        CHECK_REPLY GUEST_GLES_PROTO
        mov     r0, #'H'
        bl      .Lputc

        /* Shipping PRESENT_SURFACE writes into a CA-shaped caller buffer. Use
         * LCD scanout RAM as that buffer so the full EAGL->RAM->LCD chain is
         * visible without claiming that a CA surface/layer was created. */
        ldr     r0, =FB0
        ldr     r1, =FB_STRIDE
        ldr     r2, =FB_WIDTH
        ldr     r3, =FB_HEIGHT
        ldr     r5, =GLES_SURFACE_BGRA32
        ldr     r6, =SURFACE_ARGS
        str     r0, [r6, #0]
        str     r1, [r6, #4]
        str     r2, [r6, #8]
        str     r3, [r6, #12]
        str     r5, [r6, #16]

        /* This exact default drawable size is announced through the public
         * ops; the host code leaves the 320x480 FBO allocation intact. */
        GLES_PREP GLES_OP_DRAWABLE_STORAGE, 2, 0
        ldr     r0, =FB_WIDTH
        str     r0, [r7, #20]
        ldr     r0, =FB_HEIGHT
        str     r0, [r7, #24]
        mcr     p15, 3, r7, c15, c15, 0
        CHECK_REPLY 0

        GLES_PREP GLES_SLOT_VIEWPORT, 4, 0
        mov     r0, #0
        str     r0, [r7, #20]
        str     r0, [r7, #24]
        ldr     r0, =FB_WIDTH
        str     r0, [r7, #28]
        ldr     r0, =FB_HEIGHT
        str     r0, [r7, #32]
        mcr     p15, 3, r7, c15, c15, 0
        CHECK_REPLY 0

        ldr     r8, =.Lcolors
        mov     r11, #7
.Lstage:
        ldr     r9, [r8, #0]            @ stage marker
        ldr     r10, [r8, #4]           @ expected host ACK

        /* Real GL clear, with each RGBA component exactly 0.0f or 1.0f. */
        GLES_PREP GLES_SLOT_CLEAR_COLOR, 4, 0
        ldr     r0, [r8, #8]
        str     r0, [r7, #20]
        ldr     r0, [r8, #12]
        str     r0, [r7, #24]
        ldr     r0, [r8, #16]
        str     r0, [r7, #28]
        ldr     r0, [r8, #20]
        str     r0, [r7, #32]
        mcr     p15, 3, r7, c15, c15, 0
        CHECK_REPLY 0

        GLES_PREP GLES_SLOT_CLEAR, 1, 0
        ldr     r0, =GL_COLOR_BUFFER_BIT
        str     r0, [r7, #20]
        mcr     p15, 3, r7, c15, c15, 0
        CHECK_REPLY 0

        /* argc=5: the spill points at all five words; inline args are not a
         * partial/trailing encoding for the production surface operation. */
        GLES_PREP GLES_OP_PRESENT_SURFACE, 5, SURFACE_ARGS
        mcr     p15, 3, r7, c15, c15, 0
        CHECK_REPLY 0

        bl      .Lwait_vblank
        mov     r0, r9
        bl      .Lputc
        mov     r6, r10
        bl      .Lwait_ack
        add     r8, r8, #24
        subs    r11, r11, #1
        bne     .Lstage

        /* Query GL error only after every stage so the oracle does not insert
         * a query between clear and present or hide a sequencing defect. */
        GLES_PREP GLES_SLOT_GET_ERROR, 0, 0
        mcr     p15, 3, r7, c15, c15, 0
        CHECK_REPLY 0

        mov     r0, #'Z'
        bl      .Lputc
.Lhalt:
        mov     r0, #7                  @ SYS_READC host-owned quit barrier
        svc     0x123456
        b       .Lhalt

/* A qemu_call_t is exactly 52 packed bytes (13 words). Seed all reply words
 * nonzero to reject a missing/no-op trap; check retval/error with LDR32s since
 * their offsets (36 and 44) are not 8-byte aligned. */
.Lprepare_qcall:
        push    {r4, lr}
        mov     r4, r0
        ldr     r7, =QCALL
        mov     r0, #0
        mov     r1, #13
.Lzero_qcall:
        str     r0, [r7], #4
        subs    r1, r1, #1
        bne     .Lzero_qcall
        ldr     r7, =QCALL
        str     r4, [r7, #0]
        ldr     r0, =REPLY_SENTINEL
        str     r0, [r7, #36]
        str     r0, [r7, #40]
        str     r0, [r7, #44]
        str     r0, [r7, #48]
        pop     {r4, pc}

.Lwait_vblank:
        push    {r0, r1, r2, lr}
        mov     r0, #1
        str     r0, [r4, #0x0c]
        mov     r2, #2
.Lvblank_loop:
        ldr     r1, [r4, #0x0c]
        tst     r1, #1
        beq     .Lvblank_loop
        str     r0, [r4, #0x0c]
        subs    r2, r2, #1
        bne     .Lvblank_loop
        pop     {r0, r1, r2, pc}

.Lwait_ack:
        push    {r0, lr}
.Lack_loop:
        mov     r0, #7                  @ SYS_READC
        svc     0x123456
        cmp     r0, r6
        bne     .Lack_loop
        pop     {r0, pc}

.Lputc:
        push    {r0, r1, r2, r3, r12, lr}
        mov     r1, sp
        strb    r0, [r1]
        mov     r0, #3                  @ SYS_WRITEC
        svc     0x123456
        pop     {r0, r1, r2, r3, r12, pc}

.Lexception:
        /* Switch off banked exception stacks before emitting a failure. */
        ldr     r0, =0x000001d3         @ SVC mode with A/I/F masked
        msr     cpsr_c, r0
.Lfailure:
        mov     r0, #'!'
        bl      .Lputc
.Lfailure_halt:
        mov     r0, #7                  @ SYS_READC host-owned quit barrier
        svc     0x123456
        b       .Lfailure_halt

        .ltorg
.Lcolors:
        .word   'A', 'a', 0x00000000, 0x3f800000, 0x00000000, 0x3f800000
        .word   'B', 'b', 0x00000000, 0x00000000, 0x3f800000, 0x3f800000
        .word   'C', 'c', 0x3f800000, 0x00000000, 0x00000000, 0x3f800000
        .word   'D', 'd', 0x3f800000, 0x3f800000, 0x00000000, 0x3f800000
        .word   'E', 'e', 0x00000000, 0x3f800000, 0x3f800000, 0x3f800000
        .word   'F', 'f', 0x3f800000, 0x00000000, 0x3f800000, 0x3f800000
        .word   'G', 'g', 0x3f800000, 0x3f800000, 0x3f800000, 0x3f800000
