/* POSIX contract for the exact bounded NAND pread helper used by the QEMU patch. */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "../firmware/engine/nand-direct-read.inc"

int main(void)
{
    char path[] = "/tmp/oldnewios-nand-read-XXXXXX";
    uint8_t expected[4096], actual[4096];
    int writer = mkstemp(path);
    if (writer < 0) return 1;
    for (size_t i = 0; i < sizeof(expected); i++) expected[i] = (uint8_t)(i * 37u + 11u);
    if (pwrite(writer, expected, sizeof(expected), 8192) != (ssize_t)sizeof(expected)) return 2;

    int reader = open(path, O_RDONLY | O_CLOEXEC);
    if (reader < 0) return 3;
    memset(actual, 0, sizeof(actual));
    if (nand_direct_pread_full(reader, actual, sizeof(actual), 8192) ||
        memcmp(actual, expected, sizeof(actual))) return 4;

    /* A second descriptor's completed write must be visible to the raw read. */
    memset(expected, 0xA7, sizeof(expected));
    if (pwrite(writer, expected, sizeof(expected), 8192) != (ssize_t)sizeof(expected)) return 5;
    memset(actual, 0, sizeof(actual));
    if (nand_direct_pread_full(reader, actual, sizeof(actual), 8192) ||
        memcmp(actual, expected, sizeof(actual))) return 6;

    /* An incomplete page must fail cleanly so the caller can use BlockBackend. */
    if (nand_direct_pread_full(reader, actual, sizeof(actual), 12288) != -EIO) return 7;
    close(reader);
    close(writer);
    unlink(path);
    return 0;
}
