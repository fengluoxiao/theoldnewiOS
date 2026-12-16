/* GPL-2.0-or-later. Native worker priorities; the OS chooses physical cores. */
#include "qemu/osdep.h"
#include <pthread.h>
#include <sys/qos.h>
void onios_thread_role(const char *role)
{
    qos_class_t qos = !strcmp(role, "graphics") ? QOS_CLASS_USER_INTERACTIVE : QOS_CLASS_USER_INITIATED;
    int result = pthread_set_qos_class_self_np(qos, 0);
    fprintf(stderr, "[FIRMWARE-THREAD] role=%s qos=%s result=%d host-logical-cores=%ld\n",
            role, qos == QOS_CLASS_USER_INTERACTIVE ? "interactive" : "initiated", result,
            sysconf(_SC_NPROCESSORS_ONLN));
}
