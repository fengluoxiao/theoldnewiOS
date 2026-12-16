/* GPL-2.0-or-later. A bounded pixel layout conversion, independent of GL. */
#ifndef ONIOS_UNPACK_H
#define ONIOS_UNPACK_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
static bool onios_tighten_rows(const void *src, size_t source_bytes,
    void *dst, size_t destination_bytes, size_t width, size_t height,
    size_t bytes_per_pixel, size_t stride)
{
    if (!src || !dst || !width || !height || !bytes_per_pixel ||
        width > SIZE_MAX / bytes_per_pixel) return false;
    size_t row = width * bytes_per_pixel;
    if (stride < row || height > SIZE_MAX / row ||
        destination_bytes < height * row || source_bytes < row ||
        height - 1 > (source_bytes - row) / stride) return false;
    for (size_t y = 0; y < height; y++)
        memcpy((uint8_t *)dst + y * row, (const uint8_t *)src + y * stride, row);
    return true;
}
#endif
