#include "qemu/osdep.h"
#include "aarch64_host_bridge.h"
#include "hw/core/cpu.h"
#include "qemu/main-loop.h"
#include "system/replay.h"
#include "system/system.h"

int (*qemu_main)(void);

/*
 * The host app binds its AArch64 lifecycle object before qemu_init().  QEMU
 * itself remains the owner of the virtual machine and its RAM.  These entry
 * points are the only bridge between QEMU's real CPU/semihost path and that
 * host object: CPU entry is sampled from the initialized CPU class, console
 * bytes are delivered from WRITEC, and the guest exit status comes from the
 * native semihost handler.
 */
static struct onios_aarch64_host *qemu_ios_host;
static bool qemu_ios_host_started;

void qemu_ios_bind_host_bridge(struct onios_aarch64_host *host)
{
    qemu_ios_host = host;
    qemu_ios_host_started = false;
}

void qemu_ios_guest_console(uint8_t byte)
{
    if (qemu_ios_host) {
        onios_aarch64_host_semihost_writec(qemu_ios_host, byte);
    }
}

void qemu_ios_guest_exit(int status)
{
    if (qemu_ios_host) {
        onios_aarch64_host_guest_exit(qemu_ios_host, status);
    }
}

int qemu_ios_main(int argc, char **argv)
{
    int status;
    CPUState *cpu;
    CPUClass *cpu_class;
    vaddr entry;

    qemu_init(argc, argv);

    cpu = qemu_get_cpu(0);
    cpu_class = cpu ? CPU_GET_CLASS(cpu) : NULL;
    entry = (cpu_class && cpu_class->get_pc) ?
            cpu_class->get_pc(cpu) : 0;
    if (qemu_ios_host && !qemu_ios_host_started) {
        if (!cpu || !cpu_class || !cpu_class->get_pc ||
            onios_aarch64_host_guest_started(qemu_ios_host,
                                             (uint64_t)entry) != 0) {
            onios_aarch64_host_fail(qemu_ios_host, -21);
        } else {
            qemu_ios_host_started = true;
        }
    }

    bql_unlock();
    replay_mutex_unlock();

    replay_mutex_lock();
    bql_lock();
    status = qemu_main_loop();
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

    return status;
}
