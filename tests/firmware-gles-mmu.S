/* GPL-2.0-or-later. Authored ARMv6 MMU-on guest-services -> EAGL -> LCD fixture.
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
        .equ QCALL,                   0x00400000
        .equ SURFACE_ARGS,            0x00401000
        .equ SVC_STACK,               0x0800f000
        .equ USER_STACK,              0x00499000
        .equ STACK_PAGE_VA,           0x00498000
        .equ STACK_PAGE_PA,           0x0800d000
        .equ FB_VA,                   0x00402000
        .equ FB_BYTES,                FB_WIDTH*FB_HEIGHT*4
        .equ FB_PAGES,                FB_BYTES/4096
        .equ QCALL_PA,                0x0800e000
        .equ SPILL_PA,                0x0800c000
        .equ QCALL_ALIAS,             0x00500000
        .equ L1_PA,                   0x08004000
        .equ L2_PA,                   0x08002000
        .equ ALIAS_L2_PA,             0x08003000
        .equ MMU_ALIAS_SENTINEL,      0xa63d19b7
        .equ BUFFER_CANARY,           0x83d2cf61

/* TTBCR.N=0 short descriptors: L1 is 16 KiB, each coarse L2 is 1 KiB.
 * Reject layout drift before native engine compilation. Stacks grow down. */
.if (L1_PA & 0x3fff) || (L2_PA & 0x3ff) || (ALIAS_L2_PA & 0x3ff)
.error "ARMv6 translation-table alignment"
.endif
.if (L2_PA + 1024 > ALIAS_L2_PA) || (ALIAS_L2_PA + 1024 > L1_PA)
.error "translation tables overlap"
.endif
.if (L1_PA + 16384 > SPILL_PA) || (SPILL_PA + 4096 > STACK_PAGE_PA)
.error "tables, spill and user-stack RAM overlap"
.endif
.if (STACK_PAGE_PA + 4096 > QCALL_PA) || (QCALL_PA + 256 > SVC_STACK - 256)
.error "request and banked stack RAM overlap"
.endif
.if (SVC_STACK > FB0) || (FB_BYTES % 4096) || (FB_PAGES != 150)
.error "framebuffer physical extent or page count"
.endif
.if (FB_VA + FB_BYTES != STACK_PAGE_VA) || (USER_STACK != STACK_PAGE_VA + 4096)
.error "framebuffer must end before a downward-growing user stack"
.endif
.if (QCALL & 4095) || (SURFACE_ARGS & 4095) || (FB_VA & 4095)
.error "request, spill and framebuffer VA alignment"
.endif
.if (QCALL_PA & 4095) || (SPILL_PA & 4095) || (FB0 & 4095)
.error "request, spill and framebuffer PA alignment"
.endif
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
        ldr     r1, =BUFFER_CANARY
        ldr     r0, [r7, #52]           @ immediately after the full request
        cmp     r0, r1
        bne     .Lfailure
        ldr     r0, =SURFACE_ARGS
        ldr     r0, [r0, #20]           @ immediately after all five spill words
        cmp     r0, r1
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
        bl      .Lsetup_mmu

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

        /* M is emitted only after PL1 control-register checks and these real
         * PL0 alias accesses. No guest code stores any framebuffer pixel. */
        ldr     r0, =QCALL_ALIAS
        ldr     r1, =MMU_ALIAS_SENTINEL
        str     r1, [r0]
        ldr     r0, =QCALL
        ldr     r2, [r0]
        cmp     r2, r1
        bne     .Lfailure
        ldr     r0, =QCALL_PA            @ separately mapped identity RAM alias
        ldr     r2, [r0]
        cmp     r2, r1
        bne     .Lfailure
        ldr     r1, =BUFFER_CANARY
        ldr     r0, =QCALL
        str     r1, [r0, #52]
        ldr     r0, =SURFACE_ARGS
        str     r1, [r0, #20]
        ldr     r0, =SPILL_PA
        ldr     r2, [r0, #20]
        cmp     r2, r1
        bne     .Lfailure
        mov     r0, #'M'
        bl      .Lputc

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
        ldr     r0, =FB_VA              @ VA is distinct from LCD's physical FB0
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

/* ARMv6 extended short descriptors, no caches, domain 0 client (not manager).
 * Identity sections preserve boot ROM, SVC stack/RAM and LCD MMIO. The User
 * request, spill, framebuffer and stack use a separately populated coarse L2. */
.Lsetup_mmu:
        push    {r4-r8, lr}
        ldr     r0, =L1_PA
        mov     r1, #4096
        bl      .Lzero_words
        ldr     r0, =L2_PA
        mov     r1, #256
        bl      .Lzero_words
        ldr     r0, =ALIAS_L2_PA
        mov     r1, #256
        bl      .Lzero_words

        ldr     r4, =L1_PA
        ldr     r0, =0x00000c02          @ ROM VA0 -> PA0, section AP=3
        str     r0, [r4, #0]
        ldr     r0, =0x08000c02          @ RAM identity, retains SVC stack
        str     r0, [r4, #0x200]
        ldr     r0, =0x38900c02          @ LCD identity, strongly ordered
        str     r0, [r4, #0xe24]
        ldr     r0, =(L2_PA | 1)         @ coarse table, domain0
        str     r0, [r4, #0x10]
        ldr     r0, =(ALIAS_L2_PA | 1)
        str     r0, [r4, #0x14]

        ldr     r4, =L2_PA
        ldr     r0, =(QCALL_PA | 0x32)   @ small page, AP=3, APX=0, XN=0
        str     r0, [r4, #0]
        ldr     r0, =(SPILL_PA | 0x32)
        str     r0, [r4, #4]
        add     r5, r4, #8
        ldr     r0, =(FB0 | 0x32)
        mov     r1, #FB_PAGES
.Lmap_fb_page:
        str     r0, [r5], #4
        add     r0, r0, #4096
        subs    r1, r1, #1
        bne     .Lmap_fb_page
        ldr     r0, =(STACK_PAGE_PA | 0x32)
        str     r0, [r4, #0x260]
        ldr     r4, =ALIAS_L2_PA
        ldr     r0, =(QCALL_PA | 0x32)
        str     r0, [r4]

        mov     r0, #0
        mcr     p15, 0, r0, c13, c0, 0  @ FCSEIDR: no FCSE VA rewrite
        mcr     p15, 0, r0, c13, c0, 1  @ ContextIDR/ASID=0
        mcr     p15, 0, r0, c2, c0, 2   @ TTBCR.N=0
        ldr     r0, =L1_PA
        mcr     p15, 0, r0, c2, c0, 0   @ TTBR0, NC and non-shareable
        mov     r0, #1
        mcr     p15, 0, r0, c3, c0, 0   @ domain0 client; check AP rights
        mov     r0, #0
        mcr     p15, 0, r0, c7, c10, 4  @ drain write buffer / ARMv6 DSB
        mcr     p15, 0, r0, c8, c7, 0   @ invalidate unified TLB
        mrc     p15, 0, r0, c1, c0, 0
        bic     r0, r0, #4              @ data cache off
        bic     r0, r0, #0x1000         @ instruction cache off
        bic     r0, r0, #0x2000         @ low exception vectors
        orr     r0, r0, #0x00800000     @ XP: extended short descriptors
        orr     r0, r0, #1              @ MMU on
        mcr     p15, 0, r0, c1, c0, 0
        mov     r0, #0
        mcr     p15, 0, r0, c7, c5, 4   @ flush prefetch / ARMv6 ISB

        /* Privileged registers are read while still in SVC, never from USR. */
        mrc     p15, 0, r0, c1, c0, 0
        tst     r0, #1
        beq     .Lfailure
        tst     r0, #0x00800000
        beq     .Lfailure
        mrc     p15, 0, r0, c2, c0, 0
        ldr     r1, =L1_PA
        cmp     r0, r1
        bne     .Lfailure
        mrc     p15, 0, r0, c2, c0, 2
        cmp     r0, #0
        bne     .Lfailure
        mrc     p15, 0, r0, c3, c0, 0
        cmp     r0, #1
        bne     .Lfailure
        mrc     p15, 0, r0, c13, c0, 0
        cmp     r0, #0
        bne     .Lfailure
        pop     {r4-r8, pc}

.Lzero_words:
        mov     r2, #0
.Lzero_word:
        str     r2, [r0], #4
        subs    r1, r1, #1
        bne     .Lzero_word
        bx      lr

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
