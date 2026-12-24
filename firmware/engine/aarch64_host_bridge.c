/* iOS27-independent AArch64 host lifecycle and ELF loader. */
#include "aarch64_host_bridge.h"

#include <stdlib.h>
#include <string.h>

enum { ELFCLASS64 = 2, ELFDATA2LSB = 1, EM_AARCH64 = 183,
       ET_EXEC = 2, ET_DYN = 3, PT_LOAD = 1, EI_NIDENT = 16,
       ELF64_EHDR_SIZE = 64, ELF64_PHDR_SIZE = 56 };

struct onios_aarch64_host {
    struct onios_aarch64_host_config config;
    uint8_t *ram;
    enum onios_aarch64_host_state state;
    uint64_t entry;
    uint64_t pc;
    int exit_status;
    int error;
    bool jit_ready;
};

static uint16_t rd16(const uint8_t *p) { return (uint16_t)p[0] | ((uint16_t)p[1] << 8); }
static uint32_t rd32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static uint64_t rd64(const uint8_t *p) {
    return (uint64_t)rd32(p) | ((uint64_t)rd32(p + 4) << 32);
}
static bool add_ok(uint64_t a, uint64_t b, uint64_t *out) {
    if (UINT64_MAX - a < b) return false;
    *out = a + b;
    return true;
}

static void transition(struct onios_aarch64_host *host, enum onios_aarch64_host_state state) {
    host->state = state;
    if (host->config.state_changed) host->config.state_changed(host->config.opaque, state);
}

int onios_aarch64_host_create(const struct onios_aarch64_host_config *config,
                              struct onios_aarch64_host **out_host) {
    if (!config || !out_host) return -1;
    if (!config->full_system) {
        if (!config->ram_size) return -1;
        const uint64_t max_size = (uint64_t)(size_t)-1;
        if (config->ram_size > max_size) return -1;
        uint64_t ram_end;
        if (!add_ok(config->ram_base, config->ram_size, &ram_end)) return -1;
        (void)ram_end;
    }
    struct onios_aarch64_host *host = (struct onios_aarch64_host *)calloc(1, sizeof(*host));
    if (!host) return -2;
    host->config = *config;
    host->jit_ready = config->jit_ready;
    if (!config->full_system) {
        host->ram = (uint8_t *)calloc(1, (size_t)config->ram_size);
        if (!host->ram) { free(host); return -3; }
    }
    host->state = ONIOS_AARCH64_HOST_NEW;
    *out_host = host;
    return 0;
}

void onios_aarch64_host_destroy(struct onios_aarch64_host *host) {
    if (!host) return;
    free(host->ram);
    free(host);
}

int onios_aarch64_host_load_elf(struct onios_aarch64_host *host,
                                const void *image, size_t image_size) {
    if (host && host->config.full_system) return -27;
    if (!host || !image || host->state != ONIOS_AARCH64_HOST_NEW) return -10;
    if (image_size < ELF64_EHDR_SIZE) return -11;
    const uint8_t *bytes = (const uint8_t *)image;
    if (bytes[0] != 0x7f || bytes[1] != 'E' || bytes[2] != 'L' || bytes[3] != 'F' ||
        bytes[4] != ELFCLASS64 || bytes[5] != ELFDATA2LSB || bytes[6] != 1) return -12;
    if (rd16(bytes + 16) != ET_EXEC && rd16(bytes + 16) != ET_DYN) return -13;
    if (rd16(bytes + 18) != EM_AARCH64 || rd16(bytes + 52) != ELF64_EHDR_SIZE ||
        rd16(bytes + 54) < ELF64_PHDR_SIZE) return -14;
    uint64_t entry = rd64(bytes + 24);
    uint64_t phoff = rd64(bytes + 32);
    uint16_t phentsize = rd16(bytes + 54);
    uint16_t phnum = rd16(bytes + 56);
    uint64_t phbytes;
    if (!add_ok(phoff, (uint64_t)phentsize * phnum, &phbytes) || phbytes > image_size) return -15;
    bool loaded = false, entry_in_load = false;
    uint64_t ram_end;
    if (!add_ok(host->config.ram_base, host->config.ram_size, &ram_end)) return -16;
    for (uint16_t i = 0; i < phnum; ++i) {
        const uint8_t *ph = bytes + phoff + (uint64_t)i * phentsize;
        if (rd32(ph) != PT_LOAD) continue;
        uint32_t flags = rd32(ph + 4);
        uint64_t offset = rd64(ph + 8), vaddr = rd64(ph + 16);
        uint64_t filesz = rd64(ph + 32), memsz = rd64(ph + 40);
        uint64_t file_end, guest_end;
        if (memsz < filesz || !add_ok(offset, filesz, &file_end) || file_end > image_size ||
            !add_ok(vaddr, memsz, &guest_end) || vaddr < host->config.ram_base ||
            guest_end > ram_end) return -16;
        size_t dst = (size_t)(vaddr - host->config.ram_base);
        memcpy(host->ram + dst, bytes + offset, (size_t)filesz);
        if (memsz > filesz) memset(host->ram + dst + filesz, 0, (size_t)(memsz - filesz));
        loaded = true;
        if (entry >= vaddr && entry < guest_end && (flags & 1u)) entry_in_load = true;
    }
    if (!loaded || !entry_in_load) return -17;
    host->entry = entry;
    transition(host, ONIOS_AARCH64_HOST_LOADED);
    return 0;
}

int onios_aarch64_host_prepare(struct onios_aarch64_host *host) {
    if (!host) return -20;
    if (host->config.full_system) {
        if (host->state != ONIOS_AARCH64_HOST_NEW) return -20;
    } else if (host->state != ONIOS_AARCH64_HOST_LOADED) {
        return -20;
    }
    if (host->config.translator_uses_jit && !host->jit_ready) {
        host->error = -25;
        return -25;
    }
    host->error = 0;
    transition(host, ONIOS_AARCH64_HOST_READY);
    return 0;
}

int onios_aarch64_host_set_jit_ready(struct onios_aarch64_host *host, bool ready) {
    if (!host || (host->state != ONIOS_AARCH64_HOST_NEW &&
                  host->state != ONIOS_AARCH64_HOST_LOADED)) return -26;
    host->jit_ready = ready;
    return 0;
}

int onios_aarch64_host_guest_started(struct onios_aarch64_host *host, uint64_t pc) {
    uint64_t ram_end;
    if (!host) return -21;
    if (host->state != ONIOS_AARCH64_HOST_READY ||
        (host->config.translator_uses_jit && !host->jit_ready)) {
        host->error = -21;
        return -21;
    }
    if (!host->config.full_system &&
        (!add_ok(host->config.ram_base, host->config.ram_size, &ram_end) ||
         pc < host->config.ram_base || pc >= ram_end)) {
        host->error = -21;
        return -21;
    }
    host->error = 0;
    host->pc = pc;
    transition(host, ONIOS_AARCH64_HOST_RUNNING);
    return 0;
}

int onios_aarch64_host_semihost_writec(struct onios_aarch64_host *host, uint8_t byte) {
    if (!host || host->state != ONIOS_AARCH64_HOST_RUNNING) return -22;
    if (host->config.console) host->config.console(host->config.opaque, byte);
    return 0;
}

int onios_aarch64_host_guest_exit(struct onios_aarch64_host *host, int status) {
    if (!host || host->state != ONIOS_AARCH64_HOST_RUNNING) return -23;
    host->exit_status = status;
    transition(host, ONIOS_AARCH64_HOST_EXITED);
    return 0;
}

int onios_aarch64_host_fail(struct onios_aarch64_host *host, int error) {
    if (!host || host->state == ONIOS_AARCH64_HOST_EXITED) return -24;
    host->error = error;
    transition(host, ONIOS_AARCH64_HOST_FAILED);
    return 0;
}

enum onios_aarch64_host_state onios_aarch64_host_state(const struct onios_aarch64_host *host) {
    return host ? host->state : ONIOS_AARCH64_HOST_FAILED;
}
uint64_t onios_aarch64_host_entry(const struct onios_aarch64_host *host) {
    if (!host) return 0;
    return host->config.full_system ? host->pc : host->entry;
}
int onios_aarch64_host_exit_status(const struct onios_aarch64_host *host) { return host ? host->exit_status : -1; }
int onios_aarch64_host_error(const struct onios_aarch64_host *host) { return host ? host->error : -1; }
bool onios_aarch64_host_full_system(const struct onios_aarch64_host *host) {
    return host && host->config.full_system;
}
