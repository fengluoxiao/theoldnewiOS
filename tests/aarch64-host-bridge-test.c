#include "aarch64_host_bridge.h"

#include <assert.h>
#include <stdint.h>
#include <string.h>

static void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static void put32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
    p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}
static void put64(uint8_t *p, uint64_t v) {
    put32(p, (uint32_t)v); put32(p + 4, (uint32_t)(v >> 32));
}

static uint8_t console_byte;
static void console(void *opaque, uint8_t byte) {
    uint8_t *slot = (uint8_t *)opaque;
    *slot = byte;
}

static size_t make_image(uint8_t *image, size_t capacity) {
    assert(capacity >= 0x110);
    memset(image, 0, capacity);
    image[0] = 0x7f; image[1] = 'E'; image[2] = 'L'; image[3] = 'F';
    image[4] = 2; image[5] = 1; image[6] = 1;
    put16(image + 16, 2);       /* ET_EXEC */
    put16(image + 18, 183);     /* EM_AARCH64 */
    put32(image + 20, 1);
    put64(image + 24, 0x40000000);
    put64(image + 32, 64);
    put16(image + 52, 64);
    put16(image + 54, 56);
    put16(image + 56, 1);
    uint8_t *ph = image + 64;
    put32(ph, 1);               /* PT_LOAD */
    put32(ph + 4, 5);           /* R|X */
    put64(ph + 8, 0x100);
    put64(ph + 16, 0x40000000);
    put64(ph + 32, 4);
    put64(ph + 40, 8);
    put64(ph + 48, 0x1000);
    image[0x100] = 0xaa; image[0x101] = 0xbb;
    image[0x102] = 0xcc; image[0x103] = 0xdd;
    return 0x104;
}

int main(void) {
    uint8_t image[0x110];
    struct onios_aarch64_host_config config = {
        .ram_base = 0x40000000,
        .ram_size = 0x1000,
        .translator_uses_jit = true,
        .jit_ready = false,
        .console = console,
        .opaque = &console_byte,
    };
    struct onios_aarch64_host *host = NULL;
    assert(onios_aarch64_host_create(&config, &host) == 0);
    assert(onios_aarch64_host_load_elf(host, image, make_image(image, sizeof(image))) == 0);
    assert(onios_aarch64_host_prepare(host) == -25);
    assert(onios_aarch64_host_state(host) == ONIOS_AARCH64_HOST_LOADED);
    assert(onios_aarch64_host_set_jit_ready(host, true) == 0);
    assert(onios_aarch64_host_prepare(host) == 0);
    assert(onios_aarch64_host_guest_started(host, 0x40000000) == 0);
    assert(onios_aarch64_host_semihost_writec(host, 'A') == 0);
    assert(console_byte == 'A');
    assert(onios_aarch64_host_guest_exit(host, 7) == 0);
    assert(onios_aarch64_host_state(host) == ONIOS_AARCH64_HOST_EXITED);
    assert(onios_aarch64_host_exit_status(host) == 7);
    onios_aarch64_host_destroy(host);
    return 0;
}
