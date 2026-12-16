/* Offline host lifecycle contract; no emulator or guest instructions run. */
#include <assert.h>
#include <stdlib.h>
extern int onios_run(int, char **);
extern void onios_init_complete(void);
extern _Noreturn void onios_engine_exit(int);
int qemu_ios_main(int argc, char **argv)
{
    (void)argv;
    if (argc == 2) onios_engine_exit(23);
    onios_init_complete();
    if (argc == 3) onios_engine_exit(12);
    return 7;
}
int main(int argc, char **argv)
{
    int mode = argc > 1 ? atoi(argv[1]) : 1;
    int result = onios_run(mode, argv);
    assert(result == (mode == 2 ? 23 : 7));
    assert(onios_run(mode, argv) == -2);
    return 0;
}
