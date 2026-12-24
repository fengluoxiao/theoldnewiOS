/*
 * Synthetic virtio-mmio multitouch consumer for firmware-arm64-guest.S.
 *
 * This probes only the authored full-system `virt` input transport.  It has
 * no Apple guest data or host-dependent platform assumptions beyond QEMU's
 * public 32-slot virtio-mmio bus and the VirtIO Input 1.x event queue.
 *
 * Parent contract: initialize a 16-byte-aligned RAM stack, call this function
 * after QEMU has started the virtual machine, and return a semihost exit code
 * matching w0. The parent owns .Lputc; this routine writes readiness marker T
 * once DRIVER_OK and all 64 event buffers are visible. The host may then
 * enqueue slot 0 BEGIN/UPDATE/END at the four coordinates below. Every event,
 * including SYN_REPORT boundaries, slot release and BTN_TOUCH-up, is checked
 * in guest RAM.
 */

        .text
        .balign 16
        .global onios_probe_touch
        .type   onios_probe_touch, %function
onios_probe_touch:
        stp     x29, x30, [sp, #-16]!
        stp     x19, x20, [sp, #-16]!
        stp     x21, x22, [sp, #-16]!
        stp     x23, x24, [sp, #-16]!
        stp     x25, x26, [sp, #-16]!
        stp     x27, x28, [sp, #-16]!

        /* Search every virtio-mmio window. Device command-line placement
         * deliberately does not become a guest compatibility assumption. */
        movz    w1, #0x6976
        movk    w1, #0x7472, lsl #16       // little-endian "virt"
        mov     x0, #0x0a000000            // ARM virt's first MMIO transport
        mov     w20, #32
.Ltouch_find_transport:
        ldr     w2, [x0, #0x000]
        cmp     w2, w1
        b.ne    .Ltouch_next_transport
        ldr     w2, [x0, #0x004]
        cmp     w2, #2                     // modern VirtIO MMIO version
        b.ne    .Ltouch_next_transport
        ldr     w2, [x0, #0x008]
        cmp     w2, #18                    // VIRTIO_ID_INPUT
        b.eq    .Ltouch_transport_found
.Ltouch_next_transport:
        add     x0, x0, #0x200
        subs    w20, w20, #1
        b.ne    .Ltouch_find_transport
        b       .Ltouch_failed

.Ltouch_transport_found:
        mov     x19, x0                    // transport base

        /* Negotiate VERSION_1. The build's probe-only QEMU argv disables
         * legacy transport before attaching this input device. */
        mov     w1, #1
        str     w1, [x19, #0x014]          // DEVICE_FEATURES_SEL = 1
        ldr     w2, [x19, #0x010]
        tbz     w2, #0, .Ltouch_failed     // VIRTIO_F_VERSION_1
        str     w1, [x19, #0x070]          // ACKNOWLEDGE
        mov     w2, #3
        str     w2, [x19, #0x070]          // ACKNOWLEDGE | DRIVER
        str     w1, [x19, #0x024]          // DRIVER_FEATURES_SEL = 1
        str     w1, [x19, #0x020]          // accept VERSION_1

        mov     w2, #11
        str     w2, [x19, #0x070]          // + FEATURES_OK
        ldr     w3, [x19, #0x070]
        cmp     w3, #11
        b.ne    .Ltouch_failed

        /* Prepare 64 distinct device-writable 8-byte input-event buffers. */
        adrp    x21, .Ltouch_descriptors
        add     x21, x21, :lo12:.Ltouch_descriptors
        adrp    x24, .Ltouch_event_buffers
        add     x24, x24, :lo12:.Ltouch_event_buffers
        mov     w25, #64
.Ltouch_descriptor_loop:
        str     x24, [x21]
        mov     w1, #8
        str     w1, [x21, #8]             // descriptor length
        mov     w1, #2
        strh    w1, [x21, #12]            // VIRTQ_DESC_F_WRITE
        strh    wzr, [x21, #14]           // no chained descriptor
        add     x21, x21, #16
        add     x24, x24, #8
        subs    w25, w25, #1
        b.ne    .Ltouch_descriptor_loop

        /* A non-event-suppressed available ring, initially containing all
         * descriptor IDs in ascending order. */
        adrp    x22, .Ltouch_available
        add     x22, x22, :lo12:.Ltouch_available
        strh    wzr, [x22]
        mov     w1, #64
        strh    w1, [x22, #2]             // avail.idx
        add     x2, x22, #4               // avail.ring[0]
        mov     w25, #0
.Ltouch_available_loop:
        strh    w25, [x2, x25, lsl #1]
        add     w25, w25, #1
        cmp     w25, #64
        b.ne    .Ltouch_available_loop

        adrp    x23, .Ltouch_used
        add     x23, x23, :lo12:.Ltouch_used

        /* Device event queue is VirtIO Input queue zero. */
        str     wzr, [x19, #0x030]        // QUEUE_SEL = 0
        ldr     w2, [x19, #0x034]
        cmp     w2, #64
        b.lo    .Ltouch_failed
        mov     w2, #64
        str     w2, [x19, #0x038]        // QUEUE_NUM
        str     wzr, [x19, #0x084]       // DESC high
        adrp    x1, .Ltouch_descriptors
        add     x1, x1, :lo12:.Ltouch_descriptors
        str     w1, [x19, #0x080]        // DESC low
        str     wzr, [x19, #0x094]       // AVAIL high
        adrp    x1, .Ltouch_available
        add     x1, x1, :lo12:.Ltouch_available
        str     w1, [x19, #0x090]        // AVAIL low
        str     wzr, [x19, #0x0a4]       // USED high
        adrp    x23, .Ltouch_used
        add     x23, x23, :lo12:.Ltouch_used
        str     w23, [x19, #0x0a0]       // USED low
        mov     w1, #1
        str     w1, [x19, #0x044]        // QUEUE_READY = 1
        dmb     sy

        /* Activate QEMU's input handler only after DRIVER, FEATURES_OK and
         * the configured writable event queue are ready. */
        mov     w2, #15
        str     w2, [x19, #0x070]        // + DRIVER_OK
        dmb     sy

        /* The host submits the ordered synthetic gesture only after seeing
         * this guest-originated marker. */
        mov     w0, #'T'
        bl      .Lputc

        /* Bounded wait; the enclosing native checker also has a hard process
         * deadline. Extra events are rejected before examining the payload. */
        movz    w27, #0x9680
        movk    w27, #0x0098, lsl #16    // 10,000,000 iterations
.Ltouch_wait_events:
        dmb     sy
        ldrh    w2, [x23, #2]            // used.idx
        cmp     w2, #17
        b.eq    .Ltouch_check_events
        b.hi    .Ltouch_failed
        subs    w27, w27, #1
        b.ne    .Ltouch_wait_events
        b       .Ltouch_failed

.Ltouch_check_events:
        adrp    x24, .Ltouch_event_buffers
        add     x24, x24, :lo12:.Ltouch_event_buffers
        adrp    x26, .Ltouch_expected_events
        add     x26, x26, :lo12:.Ltouch_expected_events
        mov     w25, #0
.Ltouch_event_loop:
        add     x27, x23, #4
        add     x27, x27, x25, lsl #3
        ldr     w0, [x27]                // used ring descriptor ID
        cmp     w0, w25
        b.ne    .Ltouch_failed
        ldr     w1, [x27, #4]            // exact event payload size
        cmp     w1, #8
        b.ne    .Ltouch_failed
        add     x27, x24, x0, lsl #3
        ldp     w2, w3, [x26], #8        // expected type/code and value
        ldp     w4, w5, [x27]
        cmp     w2, w4
        b.ne    .Ltouch_failed
        cmp     w3, w5
        b.ne    .Ltouch_failed
        add     w25, w25, #1
        cmp     w25, #17
        b.ne    .Ltouch_event_loop

        mov     w0, wzr
        b       .Ltouch_return
.Ltouch_failed:
        mov     w0, #1
.Ltouch_return:
        ldp     x27, x28, [sp], #16
        ldp     x25, x26, [sp], #16
        ldp     x23, x24, [sp], #16
        ldp     x21, x22, [sp], #16
        ldp     x19, x20, [sp], #16
        ldp     x29, x30, [sp], #16
        ret
        .size   onios_probe_touch, .-onios_probe_touch

        .section .rodata
        .balign 8
.Ltouch_expected_events:
        /* begin @ (12000,17000): X/Y become 5999/8499 */
        .word   0x002f0003, 0            // EV_ABS ABS_MT_SLOT 0
        .word   0x00390003, 0            // ABS_MT_TRACKING_ID 0
        .word   0x014a0001, 1            // EV_KEY BTN_TOUCH pressed
        .word   0x00350003, 5999         // ABS_MT_POSITION_X
        .word   0x00360003, 8499         // ABS_MT_POSITION_Y
        .word   0x00000000, 0            // EV_SYN SYN_REPORT
        /* move to (39000,45000): X/Y become 19499/22499 */
        .word   0x002f0003, 0
        .word   0x00390003, 0
        .word   0x014a0001, 1
        .word   0x00350003, 19499
        .word   0x00360003, 22499
        .word   0x00000000, 0
        /* end releases exactly that slot before SYN_REPORT */
        .word   0x002f0003, 0
        .word   0x00390003, -1           // signed ABS_MT_TRACKING_ID
        .word   0x00000000, 0
        .word   0x014a0001, 0            // final BTN_TOUCH release
        .word   0x00000000, 0            // final SYN_REPORT

        .section .bss
        .balign 4096
.Ltouch_descriptors:
        .skip   (16 * 64)
        .balign 4096
.Ltouch_available:
        .skip   4                       // flags + idx
        .skip   (2 * 64)                // descriptor-ID ring
        .skip   2                       // event.idx is 16-byte aligned
        .balign 4096
.Ltouch_used:
        .skip   4                       // flags + idx
        .skip   (8 * 64)                // used elements
        .balign 4096
.Ltouch_event_buffers:
        .skip   (8 * 64)                // one writable buffer per descriptor
