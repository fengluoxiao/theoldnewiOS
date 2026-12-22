#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct { unsigned long long ram_base; unsigned long long ram_size;
                 unsigned char translator_uses_jit; unsigned char jit_ready;
                 void *console; void *state_changed; void *opaque; } HostConfig;
typedef int (*CreateFn)(const HostConfig *, void **); typedef void (*DestroyFn)(void *);
typedef int (*LoadFn)(void *, const void *, size_t); typedef int (*PrepareFn)(void *);
typedef int (*StartedFn)(void *, unsigned long long); typedef int (*ExitFn)(void *, int);
typedef unsigned long long (*EntryFn)(const void *);

static unsigned char *read_all(const char *path, size_t *size) {
    FILE *file = fopen(path, "rb"); if (!file) return NULL;
    fseek(file, 0, SEEK_END); long length = ftell(file); fseek(file, 0, SEEK_SET);
    if (length <= 0) { fclose(file); return NULL; }
    unsigned char *data = malloc((size_t)length);
    if (!data || fread(data, 1, (size_t)length, file) != (size_t)length) { free(data); fclose(file); return NULL; }
    fclose(file); *size = (size_t)length; return data;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 3) return 2;
        void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL); if (!lib) return 3;
        CreateFn create = (CreateFn)dlsym(lib, "onios_aarch64_host_create");
        DestroyFn destroy = (DestroyFn)dlsym(lib, "onios_aarch64_host_destroy");
        LoadFn load = (LoadFn)dlsym(lib, "onios_aarch64_host_load_elf");
        PrepareFn prepare = (PrepareFn)dlsym(lib, "onios_aarch64_host_prepare");
        StartedFn started = (StartedFn)dlsym(lib, "onios_aarch64_host_guest_started");
        ExitFn guest_exit = (ExitFn)dlsym(lib, "onios_aarch64_host_guest_exit");
        EntryFn entry = (EntryFn)dlsym(lib, "onios_aarch64_host_entry");
        if (!create || !destroy || !load || !prepare || !started || !guest_exit || !entry) return 4;
        size_t rom_size = 0; unsigned char *rom = read_all(argv[2], &rom_size); if (!rom) return 5;
        HostConfig config = { .ram_base = 0x40000000ULL, .ram_size = 0x10000000ULL,
                              .translator_uses_jit = 1, .jit_ready = 1 };
        void *host = NULL; int rc = create(&config, &host);
        if (!rc) rc = load(host, rom, rom_size); if (!rc) rc = prepare(host);
        if (!rc) rc = started(host, entry(host)); if (!rc) rc = guest_exit(host, 0);
        printf("AARCH64_IOS_RUNTIME_DRIVER rc=%d entry=0x%llx\\n", rc, (unsigned long long)entry(host));
        destroy(host); free(rom); dlclose(lib); return rc ? 6 : 0;
    }
}
