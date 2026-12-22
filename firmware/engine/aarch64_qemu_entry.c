#include "qemu/osdep.h"
#include "aarch64_host_bridge.h"
#include "aarch64_qemu_ui.h"
#include "hw/core/cpu.h"
#include "qemu/main-loop.h"
#include "system/replay.h"
#include "system/system.h"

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
    qemu_ios_host = host;
    qemu_ios_host_started = false;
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
    int status;

    qemu_init(argc, argv);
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
    qemu_cleanup(status);
    bql_unlock();
    replay_mutex_unlock();

    qemu_ios_host = NULL;
    qemu_ios_host_started = false;
    return status;
}
