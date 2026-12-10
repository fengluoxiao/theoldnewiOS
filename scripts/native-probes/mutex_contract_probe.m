// Independent iOS27 libpthread reference, compiled only into the CI host.
#include <pthread.h>
#include <errno.h>
#include <unistd.h>
struct unlock_case { pthread_mutex_t *mutex; int result; };
static void *unlock_later(void *pointer) {
    struct unlock_case *value = pointer;
    usleep(20000);
    value->result = pthread_mutex_unlock(value->mutex);
    return NULL;
}
int oldnewios_ci_native_mutex_contract(void) {
    pthread_mutexattr_t attr;
    pthread_mutex_t mutex;
    pthread_t helper;
    if (pthread_mutexattr_init(&attr)) return 1;
    if (pthread_mutexattr_settype(&attr, PTHREAD_MUTEX_NORMAL)) return 2;
    if (pthread_mutex_init(&mutex, &attr)) return 3;
    if (pthread_mutex_lock(&mutex)) return 4;
    struct unlock_case value = { &mutex, -1 };
    if (pthread_create(&helper, NULL, unlock_later, &value)) return 5;
    int second = pthread_mutex_lock(&mutex);
    pthread_join(helper, NULL);
    if (second || value.result) return 6;
    if (pthread_mutex_unlock(&mutex)) return 7;
    if (pthread_mutex_destroy(&mutex)) return 8;
    if (pthread_mutexattr_settype(&attr, PTHREAD_MUTEX_ERRORCHECK)) return 9;
    if (pthread_mutex_init(&mutex, &attr)) return 10;
    if (pthread_mutex_lock(&mutex)) return 11;
    if (pthread_mutex_lock(&mutex) != EDEADLK) return 12;
    if (pthread_mutex_trylock(&mutex) != EBUSY) return 13;
    if (pthread_mutex_unlock(&mutex)) return 14;
    if (pthread_mutex_destroy(&mutex)) return 15;
    if (pthread_mutexattr_settype(&attr, PTHREAD_MUTEX_RECURSIVE)) return 16;
    if (pthread_mutex_init(&mutex, &attr)) return 17;
    if (pthread_mutex_lock(&mutex) || pthread_mutex_lock(&mutex)) return 18;
    if (pthread_mutex_unlock(&mutex) || pthread_mutex_unlock(&mutex)) return 19;
    if (pthread_mutex_destroy(&mutex)) return 20;
    pthread_mutexattr_destroy(&attr);
    return 0;
}
