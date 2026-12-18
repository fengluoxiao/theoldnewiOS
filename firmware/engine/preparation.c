/* GPL-2.0-or-later. Preparation phases retain one initialized device. All
 * VM/property operations run on its event loop under the BQL. Never re-init. */
#include "qemu/osdep.h"
#include "hw/core/boards.h"
#include "qemu-ios-ui.h"
#include "qapi/error.h"
#include "qom/object.h"
#include "system/cpus.h"
#include "system/runstate.h"
#include "system/system.h"

bool onios_host_foreground(void);

enum { ONFW_PREP_RUNNING=1, ONFW_PREP_HALTED=2, ONFW_PREP_CHECKPOINT=3,
       ONFW_PREP_SUSPENDED=4, ONFW_PREP_QUEUED=5 };
static int onfw_prep_status;
static int onfw_prep_command;
static char *onfw_prep_kboot;

static void onfw_prep_bh(void *unused)
{
    int command = qatomic_xchg(&onfw_prep_command, 0);
    int result = -1;
    if (!qemu_ios_ui_ready()) {
        goto done;
    }
    if (command == 2) {
        vm_stop(RUN_STATE_PAUSED); /* completes NAND drain + flush callbacks */
    } else if (command == 3) {
        if (runstate_is_running() || !onios_host_foreground()) {
            goto done;
        }
        /* The sole mutable boot input. NAND/NOR/identity/backends must match
         * the initialized machine; the host enforces that argv contract. */
        if (onfw_prep_kboot) {
            Error *err = NULL;
            object_property_set_str(OBJECT(current_machine), "kboot", onfw_prep_kboot, &err);
            if (err) {
                error_report_err(err);
                result = -3;
                goto done;
            }
        }
        qemu_system_reset(SHUTDOWN_CAUSE_HOST_QMP_SYSTEM_RESET);
        if (qemu_ios_ui_guest_shutdown_confirmed()) {
            result = -4;
            goto done;
        }
        runstate_set(RUN_STATE_PRELAUNCH);
        vm_start();
    }
    if (qemu_ios_ui_storage_failed()) {
        result = -5;
    } else if (runstate_is_running()) {
        result = ONFW_PREP_RUNNING;
    } else if (qemu_ios_ui_guest_shutdown_confirmed()) {
        /* SHUTDOWN runstate has finished synchronous NAND flush handlers. */
        result = ONFW_PREP_HALTED;
    } else {
        result = command == 2 ? ONFW_PREP_CHECKPOINT : ONFW_PREP_SUSPENDED;
    }
done:
    g_clear_pointer(&onfw_prep_kboot, g_free);
    qatomic_set(&onfw_prep_status, result);
}

/* command 1 observe, 2 checkpoint, 3 cold reset with optional new kboot.
 * There is at most one outstanding operation; caller polls before another. */
int onios_preparation_request(int command, const char *kboot)
{
    if (command < 1 || command > 3 || !qemu_ios_ui_ready()) return 0;
    int old = qatomic_read(&onfw_prep_status);
    if (old == ONFW_PREP_QUEUED || qatomic_cmpxchg(&onfw_prep_status, old, ONFW_PREP_QUEUED) != old) return 0;
    onfw_prep_kboot = kboot && *kboot ? g_strdup(kboot) : NULL;
    qatomic_set(&onfw_prep_command, command);
    qemu_ios_ui_input_later(onfw_prep_bh, NULL);
    return 1;
}
int onios_preparation_status(void) { return qatomic_read(&onfw_prep_status); }
