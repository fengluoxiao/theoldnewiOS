#include "qemu/osdep.h"
#include "aarch64_host_bridge.h"
#include "aarch64_qemu_ui.h"
#include "hw/core/cpu.h"
#include "qemu/main-loop.h"
#include "system/replay.h"
#include "system/system.h"
#include <pthread.h>

int (*qemu_main)(void);

/*
 * The host app binds its AArch64 lifecycle object before qemu_init().  QEMU
 * itself remains the owner of the virtual machine and its RAM.  These entry
 * points are the only bridge between QEMU's real CPU/semihost path and that
 * host object: CPU entry is reported immediately before the first translated
 * guest block executes, console bytes come from QEMU's common semihost
 * console-write path, and the guest exit status comes from the native
 * semihost handler.
 */
static struct onios_aarch64_host *qemu_ios_host;
static bool qemu_ios_host_started;
static pthread_mutex_t qemu_ios_jit_gate_lock = PTHREAD_MUTEX_INITIALIZER;
/* Protected by the gate lock. QEMU cleanup is terminal, even on init failure. */
static bool qemu_ios_main_entered;
/* 0=pending, 1=actual QEMU region ready, 2=host timed out/cancelled. */
static int qemu_ios_jit_gate;

static void qemu_ios_note_started(CPUState *cpu, uint64_t known_pc)
{
    CPUClass *cpu_class;
    vaddr entry = known_pc;

    if (!qemu_ios_host || qemu_ios_host_started) {
        return;
    }
    cpu_class = cpu ? CPU_GET_CLASS(cpu) : NULL;
    if (!entry && cpu_class && cpu_class->get_pc) {
        entry = cpu_class->get_pc(cpu);
    }
    if (!cpu || !cpu_class || !entry ||
        onios_aarch64_host_guest_started(qemu_ios_host,
                                         (uint64_t)entry) != 0) {
        onios_aarch64_host_fail(qemu_ios_host, -21);
    } else {
        qemu_ios_host_started = true;
    }
}

void qemu_ios_bind_host_bridge(struct onios_aarch64_host *host)
{
    pthread_mutex_lock(&qemu_ios_jit_gate_lock);
    if (!qemu_ios_main_entered) {
        qemu_ios_host = host;
        qemu_ios_host_started = false;
        qemu_ios_jit_gate = 0;
    }
    pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
}

/*
 * Called by the embedded QEMU tcg_region_init() hook only after its native
 * executable buffer allocation and (on iOS 26+) universal.js prepare/detach
 * breakpoints have returned. This is the sole transition that opens the host
 * bridge's JIT gate; app-side URL acceptance or debugger attachment alone is
 * not sufficient.
 */
int qemu_ios_jit_regions_ready(void)
{
    int result;
    pthread_mutex_lock(&qemu_ios_jit_gate_lock);
    if (!qemu_ios_host) {
        pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
        return -30;
    }
    if (qemu_ios_jit_gate == 2) {
        pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
        return -33;
    }
    if (qemu_ios_jit_gate == 1) {
        enum onios_aarch64_host_state state =
            onios_aarch64_host_state(qemu_ios_host);
        result = state == ONIOS_AARCH64_HOST_READY ||
                 state == ONIOS_AARCH64_HOST_RUNNING ? 0 : -31;
        pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
        return result;
    }
    result = onios_aarch64_host_set_jit_ready(qemu_ios_host, true);
    if (result != 0) {
        onios_aarch64_host_fail(qemu_ios_host, result);
        pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
        return result;
    }
    result = onios_aarch64_host_prepare(qemu_ios_host);
    if (result != 0) {
        onios_aarch64_host_fail(qemu_ios_host, result);
        pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
        return result;
    }
    qemu_ios_jit_gate = 1;
    pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
    return 0;
}

/* Called by the host if QEMU has not completed its real region protocol in the
 * bounded start window. A late region callback then cannot open the gate. */
int qemu_ios_cancel_jit_start(void)
{
    int result = 0;
    pthread_mutex_lock(&qemu_ios_jit_gate_lock);
    if (qemu_ios_jit_gate == 1) {
        result = 1; /* region callback won the race; guest start may continue */
    } else if (qemu_ios_jit_gate == 2) {
        result = 0;
    } else if (!qemu_ios_host) {
        result = -30;
    } else {
        qemu_ios_jit_gate = 2;
        result = onios_aarch64_host_fail(qemu_ios_host, -33);
    }
    pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
    return result;
}

/*
 * Called from accel/tcg/cpu-exec.c immediately before the first translated
 * block is handed to TCG.  This is a real CPU execution boundary rather than
 * a machine-reset callback.
 */
void qemu_ios_guest_started_cpu(CPUState *cpu, uint64_t pc)
{
    qemu_ios_note_started(cpu, pc);
}

/* Called from the shared semihost console write path for WRITEC/WRITE0/WRITE. */
void qemu_ios_guest_console_cpu(CPUState *cpu, const uint8_t *bytes, size_t len)
{
    size_t index;

    if (!qemu_ios_host) {
        return;
    }
    qemu_ios_note_started(cpu, 0);
    if (onios_aarch64_host_state(qemu_ios_host) !=
        ONIOS_AARCH64_HOST_RUNNING) {
        return;
    }
    for (index = 0; index < len; index++) {
        onios_aarch64_host_semihost_writec(qemu_ios_host, bytes[index]);
    }
}

/*
 * Called from PL011's transmit path.  UEFI and the guest kernel can report
 * progress on the serial UART even though their diagnostics do not use Arm
 * semihosting; this feeds the same host console callback as semihost output.
 */
void qemu_ios_guest_serial(uint8_t byte)
{
    if (qemu_ios_host &&
        onios_aarch64_host_state(qemu_ios_host) ==
            ONIOS_AARCH64_HOST_RUNNING) {
        onios_aarch64_host_semihost_writec(qemu_ios_host, byte);
    }
}

void qemu_ios_guest_exit_cpu(CPUState *cpu, int status)
{
    if (qemu_ios_host) {
        qemu_ios_note_started(cpu, 0);
        onios_aarch64_host_guest_exit(qemu_ios_host, status);
    }
}

int qemu_ios_main(int argc, char **argv)
{
    int status = 0;

    pthread_mutex_lock(&qemu_ios_jit_gate_lock);
    if (qemu_ios_main_entered) {
        pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
        return -EALREADY;
    }
    qemu_ios_main_entered = true;
    pthread_mutex_unlock(&qemu_ios_jit_gate_lock);

    qemu_init(argc, argv);
    /* Do not enter the QEMU run loop unless the real TCG code region completed
     * the debugger protocol and opened the host bridge gate. */
    pthread_mutex_lock(&qemu_ios_jit_gate_lock);
    if (qemu_ios_host &&
        onios_aarch64_host_state(qemu_ios_host) != ONIOS_AARCH64_HOST_READY) {
        status = -32;
        onios_aarch64_host_fail(qemu_ios_host, status);
    }
    pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
    if (status) {
        goto cleanup;
    }
    (void)qemu_ios_ui_attach();

    bql_unlock();
    replay_mutex_unlock();

    replay_mutex_lock();
    bql_lock();
    status = qemu_main_loop();
    qemu_ios_ui_detach();
    if (qemu_ios_host && qemu_ios_host_started &&
        onios_aarch64_host_state(qemu_ios_host) ==
            ONIOS_AARCH64_HOST_RUNNING) {
        if (status == 0) {
            onios_aarch64_host_guest_exit(qemu_ios_host, 0);
        } else {
            onios_aarch64_host_fail(qemu_ios_host, status);
        }
    }
cleanup:
    qemu_cleanup(status);
    pthread_mutex_lock(&qemu_ios_jit_gate_lock);
    qemu_ios_host = NULL;
    qemu_ios_host_started = false;
    pthread_mutex_unlock(&qemu_ios_jit_gate_lock);
    bql_unlock();
    replay_mutex_unlock();
    return status;
}
