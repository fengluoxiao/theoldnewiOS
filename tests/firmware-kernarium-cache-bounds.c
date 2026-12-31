#include <stdio.h>
#include <string.h>

typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long long u64;

static u8 fixture[0x220];
static unsigned readable;

static int read_at(int file, void *destination, u64 count, u64 offset) {
    if (file != 3 || offset > readable || count > readable - offset) return -1;
    memcpy(destination, fixture + offset, count);
    return 0;
}

#include "cache-bounds.inc"

static void store_le(unsigned position, unsigned width, u64 value) {
    for (unsigned index = 0; index < width; ++index)
        fixture[position + index] = (u8)(value >> (index * 8));
}

static int expect(const char *label, int expected, u64 size) {
    int actual = cache_file_has_mapped_bytes(3, size);
    if (expected == actual) return 0;
    fprintf(stderr, "%s: expected %d, got %d\n", label, expected, actual);
    return 1;
}

static int expect_name(const char *name, int expected) {
    int actual = cache_file_name_is_mapped(name, (unsigned)strlen(name));
    if (expected == actual) return 0;
    fprintf(stderr, "%s: expected %d, got %d\n", name, expected, actual);
    return 1;
}

int main(void) {
    memcpy(fixture, "dyld_v1", 7);
    store_le(0x10, 4, 0x200);
    store_le(0x14, 4, 1);
    store_le(0x208, 8, 0x13c60000);
    store_le(0x210, 8, 0x84000);
    readable = sizeof(fixture);
    int failed = expect("mapping ends at EOF", 1, 0x13ce4000) |
                 expect("one byte missing", 0, 0x13ce3fff) |
                 expect("observed 275 MiB truncation", 0, 0x11300000) |
                 expect("short header", 0, 0x1ff) |
                 expect("short mapping table", 0, 0x21f);
    --readable;
    failed |= expect("short read despite reported length", 0, 0x13ce4000);
    ++readable;
    store_le(0x210, 8, ~0ULL);
    failed |= expect("overflowing file offset", 0, 0x13ce4000);
    store_le(0x210, 8, 0x84000);
    store_le(0x208, 8, ~0ULL);
    failed |= expect("overflowing mapping length", 0, 0x13ce4000);
    store_le(0x208, 8, 0x13c60000);
    store_le(0x14, 4, 0);
    failed |= expect("empty mapping table", 0, 0x13ce4000);
    store_le(0x14, 4, 1);
    fixture[0] = 0;
    failed |= expect("wrong magic", 0, 0x13ce4000);

    failed |= expect_name("dyld_shared_cache_arm64e", 1);
    failed |= expect_name("dyld_shared_cache_arm64e.000", 1);
    failed |= expect_name("dyld_shared_cache_arm64e.1", 1);
    failed |= expect_name("dyld_shared_cache_arm64e.000.dyldsymbols", 1);
    failed |= expect_name("dyld_shared_cache_arm64e.12.dylddata", 1);
    failed |= expect_name("dyld_shared_cache_arm64e.a2s", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.symbols", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.map", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.json", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.abc", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.000.", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.000.dyld", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.000.dyldSYMS", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.000.dyldsym.bols", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.000.a2s", 0);
    failed |= expect_name("dyld_shared_cache_arm64e_extra", 0);
    failed |= expect_name("xdyld_shared_cache_arm64e", 0);
    failed |= expect_name("dyld_shared_cache_arm64e..000", 0);
    failed |= expect_name("dyld_shared_cache_arm64e.-1", 0);
    return failed;
}
