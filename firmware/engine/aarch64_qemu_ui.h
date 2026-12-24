/*
 * Host-facing AArch64 QEMU display/input ABI.
 *
 * The embedded dylib exports these functions from its QEMU thread context.
 * UIKit must call the snapshot/info functions from its own thread and must
 * send all QEMU mutations through the *_touch/key/shutdown entry points:
 * this file schedules them onto QEMU's main loop instead of touching QEMU
 * objects from UIKit's thread.
 */
#ifndef ONIOS_AARCH64_QEMU_UI_H
#define ONIOS_AARCH64_QEMU_UI_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ONIOS_AARCH64_TOUCH_SLOTS 10

enum onios_aarch64_touch_action {
    ONIOS_AARCH64_TOUCH_BEGIN = 0,
    ONIOS_AARCH64_TOUCH_UPDATE = 1,
    ONIOS_AARCH64_TOUCH_END = 2,
    ONIOS_AARCH64_TOUCH_CANCEL = 3,
};

enum onios_aarch64_tablet_action {
    ONIOS_AARCH64_TABLET_UP = 0,
    ONIOS_AARCH64_TABLET_DOWN = 1,
    ONIOS_AARCH64_TABLET_MOVE = 2,
};

/*
 * Attach one DisplayChangeListener after qemu_init() and detach it after
 * qemu_main_loop returns.  Both are called by qemu_ios_main; hosts may also
 * call them directly only while no other QEMU call is running.
 */
int qemu_ios_ui_attach(void);
void qemu_ios_ui_detach(void);

/*
 * Packed little-endian BGRX (QEMU PIXMAN x8r8g8b8), stride == width * 4.
 * display_info() returns 0 on success.  copy_frame() returns the number of
 * packed frame bytes copied, or a negative error when no frame is available
 * or destination is too small.
 */
int qemu_ios_ui_display_info(uint32_t *width, uint32_t *height,
                             uint32_t *stride, uint32_t *serial);
int qemu_ios_ui_copy_frame(void *destination, size_t capacity,
                           uint32_t *width, uint32_t *height,
                           uint32_t *stride, uint32_t *serial);

/*
 * True multi-touch slots 0..9.  x and y are normalized to 0..65535 with the
 * origin at the top-left; CANCEL is delivered as an END for that slot.
 */
int qemu_ios_ui_touch(unsigned slot,
                      enum onios_aarch64_touch_action action,
                      uint16_t x, uint16_t y);

/*
 * Compatibility path for UniXNU's existing single-finger virtio-tablet
 * driver.  New guests should use qemu_ios_ui_touch with virtio-multitouch.
 */
int qemu_ios_ui_tablet_touch(enum onios_aarch64_tablet_action action,
                             uint16_t x, uint16_t y);

/* Press and release Home on QEMU's virtio-keyboard. */
int qemu_ios_ui_home(void);

/* Pause/resume QEMU's VM runstate on its main-loop thread. */
int qemu_ios_ui_pause(void);
int qemu_ios_ui_resume(void);

/* Release active touch slots and ask QEMU to stop its main loop. */
int qemu_ios_ui_shutdown(void);

#ifdef __cplusplus
}
#endif
#endif
