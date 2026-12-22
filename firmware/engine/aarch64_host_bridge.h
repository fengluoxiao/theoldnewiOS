/*
 * iOS27 host-side contract for an embedded AArch64 guest.
 *
 * This layer owns guest image validation, RAM bounds, lifecycle and semihost
 * events. It deliberately contains no CPU implementation. A QEMU AArch64
 * adapter (or another translator) must call guest_started/guest_exit around its
 * own execution loop; the host must not treat image loading as guest execution.
 */
#ifndef ONIOS_AARCH64_HOST_BRIDGE_H
#define ONIOS_AARCH64_HOST_BRIDGE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum onios_aarch64_host_state {
    ONIOS_AARCH64_HOST_NEW = 0,
    ONIOS_AARCH64_HOST_LOADED = 1,
    ONIOS_AARCH64_HOST_READY = 2,
    ONIOS_AARCH64_HOST_RUNNING = 3,
    ONIOS_AARCH64_HOST_EXITED = 4,
    ONIOS_AARCH64_HOST_FAILED = 5,
};

typedef void (*onios_aarch64_console_fn)(void *opaque, uint8_t byte);
typedef void (*onios_aarch64_state_fn)(void *opaque, enum onios_aarch64_host_state state);

struct onios_aarch64_host_config {
    uint64_t ram_base;
    uint64_t ram_size;
    bool translator_uses_jit;
    bool jit_ready;
    onios_aarch64_console_fn console;
    onios_aarch64_state_fn state_changed;
    void *opaque;
};

struct onios_aarch64_host;

int onios_aarch64_host_create(const struct onios_aarch64_host_config *config,
                              struct onios_aarch64_host **out_host);
void onios_aarch64_host_destroy(struct onios_aarch64_host *host);

/* Validate and copy an ELF64 little-endian AArch64 image into guest RAM. */
int onios_aarch64_host_load_elf(struct onios_aarch64_host *host,
                                const void *image, size_t image_size);

/* Mark the image ready for a translator. No guest instruction runs here. */
int onios_aarch64_host_prepare(struct onios_aarch64_host *host);
/* A JIT translator may enter RUNNING only after its provider is ready. */
int onios_aarch64_host_set_jit_ready(struct onios_aarch64_host *host, bool ready);

/* Called only by the actual guest CPU adapter after its reset/entry executes. */
int onios_aarch64_host_guest_started(struct onios_aarch64_host *host,
                                     uint64_t pc);
int onios_aarch64_host_semihost_writec(struct onios_aarch64_host *host,
                                       uint8_t byte);
int onios_aarch64_host_guest_exit(struct onios_aarch64_host *host, int status);
int onios_aarch64_host_fail(struct onios_aarch64_host *host, int error);

enum onios_aarch64_host_state onios_aarch64_host_state(
    const struct onios_aarch64_host *host);
uint64_t onios_aarch64_host_entry(const struct onios_aarch64_host *host);
int onios_aarch64_host_exit_status(const struct onios_aarch64_host *host);
int onios_aarch64_host_error(const struct onios_aarch64_host *host);

#ifdef __cplusplus
}
#endif
#endif
