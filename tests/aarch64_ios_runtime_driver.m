#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <stdio.h>

typedef int (*QemuMainFn)(int argc, char **argv);

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 3) return 2;
        void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL); if (!lib) return 3;
        QemuMainFn run_qemu = (QemuMainFn)dlsym(lib, "qemu_ios_main");
        if (!run_qemu) { dlclose(lib); return 4; }
        char *arguments[] = {
            "qemu-system-aarch64", "-machine", "virt,virtualization=off",
            "-cpu", "max", "-m", "128M", "-nographic",
            "-semihosting-config", "enable=on,target=native",
            "-kernel", argv[2], NULL,
        };
        int rc = run_qemu(12, arguments);
        printf("AARCH64_IOS_RUNTIME_DRIVER qemu_rc=%d\\n", rc);
        /* QEMU may still have stopped worker threads in the dylib. */
        return rc ? 6 : 0;
    }
}
