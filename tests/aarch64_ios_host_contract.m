#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <stdio.h>

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 2) return 2;
        void *handle = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
        if (!handle) { fprintf(stderr, "dlopen failed: %s\n", dlerror()); return 3; }
        const char *symbols[] = {
            "qemu_ios_main", "qemu_ios_bind_host_bridge",
            "qemu_ios_guest_started_cpu", "qemu_ios_guest_console_cpu",
            "qemu_ios_guest_serial", "qemu_ios_guest_exit_cpu",
            "onios_aarch64_host_create", "onios_aarch64_host_load_elf",
            "onios_aarch64_host_prepare", "onios_aarch64_host_guest_started",
            "onios_aarch64_host_guest_exit", "onios_aarch64_host_entry",
            "onios_aarch64_host_state", "onios_aarch64_host_full_system",
            "qemu_ios_ui_attach", "qemu_ios_ui_detach",
            "qemu_ios_ui_display_info", "qemu_ios_ui_copy_frame",
            "qemu_ios_ui_touch", "qemu_ios_ui_tablet_touch",
            "qemu_ios_ui_home", "qemu_ios_ui_pause", "qemu_ios_ui_resume",
            "qemu_ios_ui_shutdown"};
        for (size_t i = 0; i < sizeof(symbols) / sizeof(symbols[0]); ++i) {
            if (!dlsym(handle, symbols[i])) { fprintf(stderr, "missing %s\n", symbols[i]); dlclose(handle); return 4; }
        }
        printf("AARCH64_IOS_DYLIB_LOADED\n");
        dlclose(handle);
        return 0;
    }
}
