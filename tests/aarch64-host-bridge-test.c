#include "aarch64_host_bridge.h"

#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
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
static uint64_t get64(const uint8_t *p) {
    return (uint64_t)p[0] | ((uint64_t)p[1] << 8) |
           ((uint64_t)p[2] << 16) | ((uint64_t)p[3] << 24) |
           ((uint64_t)p[4] << 32) | ((uint64_t)p[5] << 40) |
           ((uint64_t)p[6] << 48) | ((uint64_t)p[7] << 56);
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

static uint8_t *read_file(const char *path, size_t *size) {
    FILE *file = fopen(path, "rb");
    if (!file) return NULL;
    if (fseek(file, 0, SEEK_END) != 0) { fclose(file); return NULL; }
    long length = ftell(file);
    if (length <= 0 || fseek(file, 0, SEEK_SET) != 0) { fclose(file); return NULL; }
    uint8_t *data = (uint8_t *)malloc((size_t)length);
    if (!data || fread(data, 1, (size_t)length, file) != (size_t)length) {
        free(data); fclose(file); return NULL;
    }
    fclose(file);
    *size = (size_t)length;
    return data;
}

int main(int argc, char **argv) {
    uint8_t image[0x110];
    size_t image_size = make_image(image, sizeof(image));
    uint8_t *file_image = NULL;
    if (argc > 1) {
        file_image = read_file(argv[1], &image_size);
        assert(file_image != NULL);
    }
    const void *image_bytes = file_image ? (const void *)file_image : (const void *)image;
    struct onios_aarch64_host_config config = {
        .ram_base = 0x40000000,
        .ram_size = 0x1000000,
        .translator_uses_jit = true,
        .jit_ready = false,
        .console = console,
        .opaque = &console_byte,
    };
    struct onios_aarch64_host *host = NULL;
    assert(onios_aarch64_host_create(&config, &host) == 0);
    assert(onios_aarch64_host_load_elf(host, image_bytes, image_size) == 0);
    assert(onios_aarch64_host_prepare(host) == -25);
    assert(onios_aarch64_host_error(host) == -25);
    assert(onios_aarch64_host_state(host) == ONIOS_AARCH64_HOST_LOADED);
    assert(onios_aarch64_host_set_jit_ready(host, true) == 0);
    assert(onios_aarch64_host_prepare(host) == 0);
    assert(onios_aarch64_host_error(host) == 0);
    assert(onios_aarch64_host_entry(host) == 0x40000000);
    assert(onios_aarch64_host_guest_started(host, onios_aarch64_host_entry(host)) == 0);
    assert(onios_aarch64_host_semihost_writec(host, 'A') == 0);
    assert(console_byte == 'A');
    assert(onios_aarch64_host_guest_exit(host, 7) == 0);
    assert(onios_aarch64_host_state(host) == ONIOS_AARCH64_HOST_EXITED);
    assert(onios_aarch64_host_exit_status(host) == 7);
    assert(!onios_aarch64_host_full_system(host));
    uint64_t elf_entry = onios_aarch64_host_entry(host);
    onios_aarch64_host_destroy(host);

    /*
     * Full-system mode must not reserve RAM from the descriptor: QEMU owns
     * its 6 GiB guest allocation.  A deliberately huge descriptor proves the
     * bridge never calls calloc(ram_size) or validates a RAM range.
     */
    struct onios_aarch64_host_config full = {
        .ram_base = 0x40000000,
        .ram_size = UINT64_MAX,
        .translator_uses_jit = true,
        .jit_ready = false,
        .console = console,
        .opaque = &console_byte,
        .full_system = true,
    };
    struct onios_aarch64_host *system = NULL;
    assert(onios_aarch64_host_create(&full, &system) == 0);
    assert(onios_aarch64_host_full_system(system));
    uint64_t system_pc = file_image ? get64(file_image + 24) :
                                      0x000000000fe00000ULL;
    assert(onios_aarch64_host_load_elf(system, image_bytes, image_size) == -27);
    assert(onios_aarch64_host_prepare(system) == -25);
    assert(onios_aarch64_host_error(system) == -25);
    assert(onios_aarch64_host_state(system) == ONIOS_AARCH64_HOST_NEW);
    assert(onios_aarch64_host_guest_started(system, system_pc) == -21);
    assert(onios_aarch64_host_error(system) == -21);
    assert(onios_aarch64_host_entry(system) == 0);
    assert(onios_aarch64_host_set_jit_ready(system, true) == 0);
    assert(onios_aarch64_host_prepare(system) == 0);
    assert(onios_aarch64_host_error(system) == 0);
    assert(onios_aarch64_host_state(system) == ONIOS_AARCH64_HOST_READY);
    assert(onios_aarch64_host_entry(system) == 0);
    /* Full-system mode accepts a CPU PC independently of the unused RAM
     * descriptor. When supplied, use the real authored ELF entry from the
     * same file that passed the ELF-loader contract above. */
    assert(onios_aarch64_host_guest_started(system, system_pc) == 0);
    assert(onios_aarch64_host_entry(system) == system_pc);
    assert(onios_aarch64_host_error(system) == 0);
    assert(onios_aarch64_host_semihost_writec(system, 'S') == 0);
    assert(console_byte == 'S');
    assert(onios_aarch64_host_guest_exit(system, 0) == 0);
    assert(onios_aarch64_host_state(system) == ONIOS_AARCH64_HOST_EXITED);
    assert(onios_aarch64_host_entry(system) == system_pc);
    onios_aarch64_host_destroy(system);

    free(file_image);
    printf("AARCH64_HOST_BRIDGE_OK elf_entry=0x%llx full_system_pc=0x%llx\n",
           (unsigned long long)elf_entry, (unsigned long long)system_pc);
    return 0;
}
