/* GPL-2.0-or-later. Standalone ARMv6 LCD/dirty-frame integration fixture. */
        .syntax unified
        .arch armv6k
        .arm
        .text
        .global _start
        .equ LCD,        0x38900000
        .equ FB0,        0x08010000
        .equ FB1,        0x08110000
        .equ PIXELS,     320*480
_start:
        cpsid aif
        ldr sp, =0x0800f000
        ldr r4, =LCD
        ldr r0, =0x00200700
        str r0, [r4, #0x20]
        ldr r0, =FB0
        str r0, [r4, #0x24]
        mov r0, #320
        str r0, [r4, #0x28]
        ldr r0, =0x014001e0
        str r0, [r4, #0x30]
        ldr r5, =FB0
        ldr r0, =0x0000ff00
        bl fill_frame
        mov r0, #0x10
        str r0, [r4, #0x04]
        bl wait_vblank
        mov r0, #'A'
        bl putc
        mov r6, #'a'
        bl wait_ack
        ldr r5, =FB0
        ldr r0, =0x000000ff
        bl fill_frame
        bl wait_vblank
        mov r0, #'B'
        bl putc
        mov r6, #'b'
        bl wait_ack
        ldr r5, =FB1
        ldr r0, =0x00ff0000
        bl fill_frame
        ldr r0, =FB1
        str r0, [r4, #0x24]
        mov r0, #0x10
        str r0, [r4, #0x04]
        bl wait_vblank
        mov r0, #'C'
        bl putc
        mov r6, #'c'
        bl wait_ack
/* More frames than the host's three immutable frame slots. Alternate dirty
 * updates and page flips so successful presentation requires real recycling. */
        ldr r5, =FB1
        ldr r0, =0x00ffff00
        bl fill_frame
        bl wait_vblank
        mov r0, #'D'
        bl putc
        mov r6, #'d'
        bl wait_ack
        ldr r5, =FB0
        ldr r0, =0x0000ffff
        bl fill_frame
        ldr r0, =FB0
        str r0, [r4, #0x24]
        mov r0, #0x10
        str r0, [r4, #0x04]
        bl wait_vblank
        mov r0, #'E'
        bl putc
        mov r6, #'e'
        bl wait_ack
        ldr r5, =FB0
        ldr r0, =0x00ff00ff
        bl fill_frame
        bl wait_vblank
        mov r0, #'F'
        bl putc
        mov r6, #'f'
        bl wait_ack
        ldr r5, =FB1
        ldr r0, =0x00ffffff
        bl fill_frame
        ldr r0, =FB1
        str r0, [r4, #0x24]
        mov r0, #0x10
        str r0, [r4, #0x04]
        bl wait_vblank
        mov r0, #'G'
        bl putc
        mov r6, #'g'
        bl wait_ack
        mov r0, #'Z'
        bl putc
/* Keep the guest halted at the semihost console until the host quits QEMU. */
1:      mov r0, #7
        svc 0x123456
        b 1b
fill_frame:
        push {r1, r2, r3, lr}
        mov r1, r0
        ldr r2, =PIXELS
2:      str r1, [r5], #4
        subs r2, r2, #1
        bne 2b
        pop {r1, r2, r3, pc}
/* Wait for actual LCD timer events, rather than a host-speed dependent loop.
 * IRQs stay masked; the model sets pending status regardless of IRQ enable. */
wait_vblank:
        push {r0, r1, r2, lr}
        mov r0, #1
        str r0, [r4, #0x0c]
        mov r2, #2
3:      ldr r1, [r4, #0x0c]
        tst r1, #1
        beq 3b
        str r0, [r4, #0x0c]
        subs r2, r2, #1
        bne 3b
        pop {r0, r1, r2, pc}
/* SYS_READC blocks this vCPU while the host captures the unchanged stage.
 * Wrong input never advances to the next framebuffer mutation. */
wait_ack:
        push {r0, lr}
4:      mov r0, #7
        svc 0x123456
        cmp r0, r6
        bne 4b
        pop {r0, pc}
putc:
        push {r0, r1, r2, r3, r12, lr}
        mov r1, sp
        mov r3, r0
        strb r3, [r1]
        mov r0, #3
        svc 0x123456
        pop {r0, r1, r2, r3, r12, pc}
