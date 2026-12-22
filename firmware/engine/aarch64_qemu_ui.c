#include "qemu/osdep.h"

#include "aarch64_frame_snapshot.h"
#include "aarch64_qemu_ui.h"
#include "qapi/error.h"
#include "qemu/aio.h"
#include "qemu/main-loop.h"
#include "system/runstate.h"
#include "ui/console.h"
#include "ui/input.h"

#include <pthread.h>
#include <string.h>

static struct onios_aarch64_frame_snapshot snapshot;
static pthread_mutex_t session_lock = PTHREAD_MUTEX_INITIALIZER;
static bool attach_in_progress;
static bool snapshot_initialized;
static bool session_active;
static DisplayChangeListener listener;
static struct touch_slot touch_slots[INPUT_EVENT_SLOTS_MAX];

_Static_assert(ONIOS_AARCH64_TOUCH_SLOTS <= INPUT_EVENT_SLOTS_MAX,
               "host touch slots exceed QEMU's slot table");

enum {
    UI_WAIT_NORMALIZED = 65535,
};

static enum onios_aarch64_frame_format
qemu_surface_format(DisplaySurface *surface, int *width, int *height,
                    int *stride)
{
    if (!surface || surface_width(surface) <= 0 ||
        surface_height(surface) <= 0 || surface_stride(surface) <= 0) {
        return 0;
    }
    *width = surface_width(surface);
    *height = surface_height(surface);
    *stride = surface_stride(surface);
    if (surface_bits_per_pixel(surface) != 32 ||
        surface_format(surface) != PIXMAN_x8r8g8b8) {
        return 0;
    }
    return ONIOS_AARCH64_FRAME_FORMAT_XRGB8888;
}

static bool qemu_ui_format_supported(DisplayChangeListener *dcl,
                                     pixman_format_code_t format)
{
    (void)dcl;
    return format == PIXMAN_x8r8g8b8;
}

static void qemu_ui_gfx_switch(DisplayChangeListener *dcl,
                               DisplaySurface *surface)
{
    (void)dcl;
    int width = 0, height = 0, stride = 0;
    enum onios_aarch64_frame_format format =
        qemu_surface_format(surface, &width, &height, &stride);
    pthread_mutex_lock(&session_lock);
    if (snapshot_initialized) {
        if (format) {
            (void)onios_aarch64_frame_snapshot_resize(
                &snapshot, width, height, stride, format,
                (const uint8_t *)surface_data(surface));
        } else {
            (void)onios_aarch64_frame_snapshot_clear(&snapshot);
        }
    }
    pthread_mutex_unlock(&session_lock);
}

static void qemu_ui_gfx_update(DisplayChangeListener *dcl,
                               int x, int y, int width, int height)
{
    if (!dcl->con) {
        return;
    }
    DisplaySurface *surface = qemu_console_surface(dcl->con);
    int surface_width_px = 0, surface_height_px = 0, stride = 0;
    enum onios_aarch64_frame_format format =
        qemu_surface_format(surface, &surface_width_px,
                            &surface_height_px, &stride);
    pthread_mutex_lock(&session_lock);
    if (snapshot_initialized) {
        if (format) {
            (void)onios_aarch64_frame_snapshot_update(
                &snapshot, surface_width_px, surface_height_px, stride,
                format, (const uint8_t *)surface_data(surface),
                x, y, width, height);
        }
    }
    pthread_mutex_unlock(&session_lock);
}

static void qemu_ui_refresh(DisplayChangeListener *dcl)
{
    if (dcl->con) {
        graphic_hw_update(dcl->con);
    }
}

static const DisplayChangeListenerOps listener_ops = {
    .dpy_name = "onios-aarch64-snapshot",
    .dpy_refresh = qemu_ui_refresh,
    .dpy_gfx_update = qemu_ui_gfx_update,
    .dpy_gfx_switch = qemu_ui_gfx_switch,
    .dpy_gfx_check_format = qemu_ui_format_supported,
};

static int qemu_ui_schedule(QEMUBHFunc *callback, void *opaque)
{
    int result = 0;
    pthread_mutex_lock(&session_lock);
    if (!session_active) {
        result = -2;
    } else {
        AioContext *context = qemu_get_aio_context();
        if (!context) {
            result = -3;
        } else {
            aio_bh_schedule_oneshot(context, callback, opaque);
        }
    }
    pthread_mutex_unlock(&session_lock);
    return result;
}

int qemu_ios_ui_attach(void)
{
    QemuConsole *console;
    pthread_mutex_lock(&session_lock);
    if (session_active || attach_in_progress) {
        pthread_mutex_unlock(&session_lock);
        return -2;
    }
    attach_in_progress = true;
    pthread_mutex_unlock(&session_lock);

    console = qemu_console_lookup_default();
    if (!console || !qemu_console_is_graphic(console) ||
        onios_aarch64_frame_snapshot_init(&snapshot) != 0) {
        pthread_mutex_lock(&session_lock);
        attach_in_progress = false;
        pthread_mutex_unlock(&session_lock);
        return -1;
    }
    memset(&listener, 0, sizeof(listener));
    listener.ops = &listener_ops;
    listener.con = console;
    listener.update_interval = GUI_REFRESH_INTERVAL_DEFAULT;
    for (unsigned index = 0; index < INPUT_EVENT_SLOTS_MAX; ++index) {
        touch_slots[index].x = 0;
        touch_slots[index].y = 0;
        touch_slots[index].tracking_id = -1;
    }
    pthread_mutex_lock(&session_lock);
    snapshot_initialized = true;
    pthread_mutex_unlock(&session_lock);
    register_displaychangelistener(&listener);
    pthread_mutex_lock(&session_lock);
    session_active = true;
    attach_in_progress = false;
    pthread_mutex_unlock(&session_lock);
    graphic_hw_update(console);
    return 0;
}

void qemu_ios_ui_detach(void)
{
    pthread_mutex_lock(&session_lock);
    if (!session_active) {
        pthread_mutex_unlock(&session_lock);
        return;
    }
    session_active = false;
    pthread_mutex_unlock(&session_lock);

    unregister_displaychangelistener(&listener);
    memset(&listener, 0, sizeof(listener));

    pthread_mutex_lock(&session_lock);
    if (snapshot_initialized) {
        snapshot_initialized = false;
        onios_aarch64_frame_snapshot_destroy(&snapshot);
    }
    attach_in_progress = false;
    pthread_mutex_unlock(&session_lock);
}

int qemu_ios_ui_display_info(uint32_t *width, uint32_t *height,
                             uint32_t *stride, uint32_t *serial)
{
    int result;
    pthread_mutex_lock(&session_lock);
    if (!session_active || !snapshot_initialized) {
        result = -1;
    } else {
        result = onios_aarch64_frame_snapshot_info(
            &snapshot, width, height, stride, serial);
    }
    pthread_mutex_unlock(&session_lock);
    return result;
}

int qemu_ios_ui_copy_frame(void *destination, size_t capacity,
                           uint32_t *width, uint32_t *height,
                           uint32_t *stride, uint32_t *serial)
{
    int result;
    pthread_mutex_lock(&session_lock);
    if (!session_active || !snapshot_initialized) {
        result = -1;
    } else {
        result = onios_aarch64_frame_snapshot_copy(
            &snapshot, destination, capacity,
            width, height, stride, serial);
    }
    pthread_mutex_unlock(&session_lock);
    return result;
}

struct touch_request {
    enum onios_aarch64_touch_action action;
    uint16_t x;
    uint16_t y;
    uint8_t slot;
};

static void qemu_ui_touch_bh(void *opaque)
{
    struct touch_request *request = (struct touch_request *)opaque;
    QemuConsole *console = qemu_console_lookup_default();
    if (console) {
        bool ended_active =
            (request->action == ONIOS_AARCH64_TOUCH_END ||
             request->action == ONIOS_AARCH64_TOUCH_CANCEL) &&
            touch_slots[request->slot].tracking_id != -1;
        InputMultiTouchType type;
        switch (request->action) {
        case ONIOS_AARCH64_TOUCH_BEGIN:
            type = INPUT_MULTI_TOUCH_TYPE_BEGIN;
            break;
        case ONIOS_AARCH64_TOUCH_UPDATE:
            type = INPUT_MULTI_TOUCH_TYPE_UPDATE;
            break;
        case ONIOS_AARCH64_TOUCH_END:
        case ONIOS_AARCH64_TOUCH_CANCEL:
            type = INPUT_MULTI_TOUCH_TYPE_END;
            break;
        default:
            g_free(request);
            return;
        }
        Error *error = NULL;
        console_handle_touch_event(
            console, touch_slots, request->slot,
            UI_WAIT_NORMALIZED, UI_WAIT_NORMALIZED,
            request->x, request->y, type, &error);
        if (error) {
            error_free(error);
        }
        if (ended_active) {
            bool any_active = false;
            for (unsigned index = 0; index < INPUT_EVENT_SLOTS_MAX; ++index) {
                if (touch_slots[index].tracking_id != -1) {
                    any_active = true;
                    break;
                }
            }
            if (!any_active) {
                qemu_input_queue_btn(console, INPUT_BUTTON_TOUCH, false);
                qemu_input_event_sync();
            }
        }
    }
    g_free(request);
}

int qemu_ios_ui_touch(unsigned slot,
                      enum onios_aarch64_touch_action action,
                      uint16_t x, uint16_t y)
{
    if (slot >= ONIOS_AARCH64_TOUCH_SLOTS ||
        action < ONIOS_AARCH64_TOUCH_BEGIN ||
        action > ONIOS_AARCH64_TOUCH_CANCEL) {
        return -1;
    }
    struct touch_request *request = g_new0(struct touch_request, 1);
    request->action = action;
    request->slot = (uint8_t)slot;
    request->x = x;
    request->y = y;
    int result = qemu_ui_schedule(qemu_ui_touch_bh, request);
    if (result) {
        g_free(request);
    }
    return result;
}

struct tablet_request {
    enum onios_aarch64_tablet_action action;
    uint16_t x;
    uint16_t y;
};

static void qemu_ui_tablet_bh(void *opaque)
{
    struct tablet_request *request = (struct tablet_request *)opaque;
    QemuConsole *console = qemu_console_lookup_default();
    if (console) {
        qemu_input_queue_abs(console, INPUT_AXIS_X, request->x,
                             0, UI_WAIT_NORMALIZED);
        qemu_input_queue_abs(console, INPUT_AXIS_Y, request->y,
                             0, UI_WAIT_NORMALIZED);
        if (request->action == ONIOS_AARCH64_TABLET_DOWN) {
            qemu_input_queue_btn(console, INPUT_BUTTON_TOUCH, true);
        } else if (request->action == ONIOS_AARCH64_TABLET_UP) {
            qemu_input_queue_btn(console, INPUT_BUTTON_TOUCH, false);
        }
        qemu_input_event_sync();
    }
    g_free(request);
}

int qemu_ios_ui_tablet_touch(enum onios_aarch64_tablet_action action,
                             uint16_t x, uint16_t y)
{
    if (action < ONIOS_AARCH64_TABLET_UP ||
        action > ONIOS_AARCH64_TABLET_MOVE) {
        return -1;
    }
    struct tablet_request *request = g_new0(struct tablet_request, 1);
    request->action = action;
    request->x = x;
    request->y = y;
    int result = qemu_ui_schedule(qemu_ui_tablet_bh, request);
    if (result) {
        g_free(request);
    }
    return result;
}

static void qemu_ui_home_bh(void *opaque)
{
    (void)opaque;
    QemuConsole *console = qemu_console_lookup_default();
    if (!console) {
        return;
    }
    qemu_input_event_send_key_qcode(console, Q_KEY_CODE_HOME, true);
    qemu_input_event_sync();
    qemu_input_event_send_key_qcode(console, Q_KEY_CODE_HOME, false);
    qemu_input_event_sync();
}

int qemu_ios_ui_home(void)
{
    return qemu_ui_schedule(qemu_ui_home_bh, NULL);
}

static void qemu_ui_shutdown_bh(void *opaque)
{
    (void)opaque;
    QemuConsole *console = qemu_console_lookup_default();
    if (console) {
        Error *error = NULL;
        bool released = false;
        for (unsigned index = 0; index < INPUT_EVENT_SLOTS_MAX; ++index) {
            if (touch_slots[index].tracking_id != -1) {
                console_handle_touch_event(
                    console, touch_slots, index,
                    UI_WAIT_NORMALIZED, UI_WAIT_NORMALIZED,
                    0, 0, INPUT_MULTI_TOUCH_TYPE_END, &error);
                released = true;
                if (error) {
                    error_free(error);
                    error = NULL;
                }
            }
        }
        if (released) {
            qemu_input_queue_btn(console, INPUT_BUTTON_TOUCH, false);
            qemu_input_event_sync();
        }
    }
    qemu_system_shutdown_request(SHUTDOWN_CAUSE_HOST_QMP_QUIT);
}

int qemu_ios_ui_shutdown(void)
{
    return qemu_ui_schedule(qemu_ui_shutdown_bh, NULL);
}
