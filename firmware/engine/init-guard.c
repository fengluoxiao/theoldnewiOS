/* GPL-2.0-or-later. Only QEMU's initializing thread may return through this
 * checkpoint. A partially initialized engine cannot be restarted in-process. */
#define _POSIX_C_SOURCE 200809L
#include <stdbool.h>
#include <stdatomic.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>

extern int qemu_ios_main(int argc, char **argv);
static atomic_bool attempted;
static _Thread_local bool initializing;
static _Thread_local sigjmp_buf checkpoint;
static _Thread_local int exit_status;

void onios_init_complete(void)
{
    initializing = false;
    fprintf(stderr, "[FIRMWARE-STAGE] initialization-complete\n");
}

_Noreturn void onios_engine_exit(int status)
{
    fprintf(stderr, "[FIRMWARE-EXIT] status=%d initialization_thread=%d\n", status, initializing);
    fflush(stderr);
    if (initializing) {
        exit_status = status;
        initializing = false;
        siglongjmp(checkpoint, 1);
    }
    /* Other threads/runtime failures retain their fatal semantics. Do not
     * longjmp across threads or pretend a failed VM can resume safely. */
    exit(status);
}

int onios_run(int argc, char **argv)
{
    if (atomic_exchange(&attempted, true)) return -2;
    if (sigsetjmp(checkpoint, 1)) {
        fprintf(stderr, "[FIRMWARE-INIT-FAILED] status=%d; reopen app before another VM\n", exit_status);
        return exit_status;
    }
    initializing = true;
    int status = qemu_ios_main(argc, argv);
    initializing = false;
    return status;
}
