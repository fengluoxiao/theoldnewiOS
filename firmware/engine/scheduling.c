/* GPL-2.0-or-later. Native worker priorities; the OS chooses physical cores. */
#include "qemu/osdep.h"
#include <pthread.h>
#include <pthread/qos.h>
#include <sys/qos.h>
void onios_thread_role(const char *role)
{
    /* Both callers (the TCI execution thread and the GLES worker) drive the
     * foreground display. Apply QoS here, on the worker itself: raising the
     * thread that launched QEMU does not raise its separately created vCPU.
     * This requests responsive scheduling, not affinity to a particular core.
     * Darwin still chooses the physical core and may apply thermal limits. */
    qos_class_t qos = QOS_CLASS_USER_INTERACTIVE;
    int result = pthread_set_qos_class_self_np(qos, 0);
    qos_class_t actual = QOS_CLASS_UNSPECIFIED;
    int relative_priority = 0;
    int query = pthread_get_qos_class_np(pthread_self(), &actual, &relative_priority);
    fprintf(stderr, "[FIRMWARE-THREAD] role=%s qos=interactive result=%d "
            "actual-qos=%u qos-query=%d relative-priority=%d "
            "core-placement=os-managed pinned=0 host-logical-cores=%ld\n",
            role, result, (unsigned)actual, query, relative_priority,
            sysconf(_SC_NPROCESSORS_ONLN));
}
