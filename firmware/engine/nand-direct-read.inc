#ifndef _WIN32
/* Complete bounded positional reads from the raw NAND file. The block-layer
 * fallback remains authoritative when this fast path cannot read the full
 * record. */
static int nand_direct_pread_full(int fd, void *buffer, uint32_t length, uint64_t offset)
{
    uint8_t *cursor = buffer;

    while (length) {
        ssize_t result = pread(fd, cursor, length, (off_t)offset);

        if (result < 0 && errno == EINTR) {
            continue;
        }
        if (result <= 0) {
            return result < 0 ? -errno : -EIO;
        }
        cursor += result;
        offset += result;
        length -= result;
    }
    return 0;
}
#endif
