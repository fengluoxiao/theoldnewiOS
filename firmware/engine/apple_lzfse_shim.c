/*
 * QEMU's DMG reader expects the open-source liblzfse entry point.  On iOS the
 * same decoder ships in Apple's Compression framework, so use that native
 * implementation instead of carrying a second decoder into the app.
 *
 * The scratch buffer is optional in the upstream API; Compression allocates
 * its own temporary state and needs no caller-provided scratch area.
 */
#include <compression.h>
#include <stddef.h>
#include <stdint.h>

size_t lzfse_decode_buffer(uint8_t *destination, size_t destination_size,
                           const uint8_t *source, size_t source_size,
                           void *scratch) {
    (void)scratch;
    return compression_decode_buffer(destination, destination_size,
                                     source, source_size, NULL,
                                     COMPRESSION_LZFSE);
}
