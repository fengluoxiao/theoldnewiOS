#include "qemu/osdep.h"
#include "qemu/main-loop.h"
#include "system/replay.h"
#include "system/system.h"

int (*qemu_main)(void);

int qemu_ios_main(int argc, char **argv)
{
    int status;

    qemu_init(argc, argv);

    bql_unlock();
    replay_mutex_unlock();

    replay_mutex_lock();
    bql_lock();
    status = qemu_main_loop();
    qemu_cleanup(status);
    bql_unlock();
    replay_mutex_unlock();

    return status;
}
