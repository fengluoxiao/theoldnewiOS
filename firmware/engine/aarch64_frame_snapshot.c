#include "aarch64_frame_snapshot.h"

#include <limits.h>
#include <stdlib.h>
#include <string.h>

enum {
    SNAPSHOT_MAX_BYTES = 64 * 1024 * 1024,
    SNAPSHOT_BYTES_PER_PIXEL = 4,
};

static int snapshot_fail(struct onios_aarch64_frame_snapshot *snapshot,
                         int error)
{
    snapshot->last_error = error;
    return error;
}

static bool packed_layout(int width, int height, size_t *stride,
                          size_t *bytes)
{
    if (width <= 0 || height <= 0) {
        return false;
    }
    if ((size_t)width > SIZE_MAX / SNAPSHOT_BYTES_PER_PIXEL) {
        return false;
    }
    *stride = (size_t)width * SNAPSHOT_BYTES_PER_PIXEL;
    if ((size_t)height > SNAPSHOT_MAX_BYTES / *stride) {
        return false;
    }
    *bytes = *stride * (size_t)height;
    return true;
}

static void copy_surface(uint8_t *destination, size_t destination_stride,
                         const uint8_t *source, size_t source_stride,
                         int width, int height)
{
    size_t row_bytes = (size_t)width * SNAPSHOT_BYTES_PER_PIXEL;
    for (int row = 0; row < height; ++row) {
        memcpy(destination + (size_t)row * destination_stride,
               source + (size_t)row * source_stride, row_bytes);
    }
}

static int resize_locked(struct onios_aarch64_frame_snapshot *snapshot,
                         int width, int height, int source_stride,
                         enum onios_aarch64_frame_format format,
                         const uint8_t *source)
{
    size_t packed_stride, bytes;
    if (format != ONIOS_AARCH64_FRAME_FORMAT_XRGB8888 || !source) {
        return snapshot_fail(snapshot, -2);
    }
    if (source_stride < 0 ||
        (size_t)source_stride < (size_t)(width > 0 ? width : 1) *
                                    SNAPSHOT_BYTES_PER_PIXEL ||
        !packed_layout(width, height, &packed_stride, &bytes)) {
        return snapshot_fail(snapshot, -3);
    }
    uint8_t *first = (uint8_t *)malloc(bytes);
    uint8_t *second = (uint8_t *)malloc(bytes);
    if (!first || !second) {
        free(first);
        free(second);
        return snapshot_fail(snapshot, -4);
    }
    copy_surface(first, packed_stride, source, (size_t)source_stride,
                 width, height);
    copy_surface(second, packed_stride, source, (size_t)source_stride,
                 width, height);
    free(snapshot->frames[0]);
    free(snapshot->frames[1]);
    snapshot->frames[0] = first;
    snapshot->frames[1] = second;
    snapshot->capacities[0] = bytes;
    snapshot->capacities[1] = bytes;
    snapshot->width = (uint32_t)width;
    snapshot->height = (uint32_t)height;
    snapshot->stride = (uint32_t)packed_stride;
    snapshot->published = 0;
    snapshot->serial++;
    snapshot->ready = true;
    snapshot->last_error = 0;
    return 0;
}

int onios_aarch64_frame_snapshot_init(
    struct onios_aarch64_frame_snapshot *snapshot)
{
    if (!snapshot) {
        return -1;
    }
    memset(snapshot, 0, sizeof(*snapshot));
    return pthread_mutex_init(&snapshot->lock, NULL) == 0 ? 0 : -1;
}

void onios_aarch64_frame_snapshot_destroy(
    struct onios_aarch64_frame_snapshot *snapshot)
{
    if (!snapshot) {
        return;
    }
    pthread_mutex_lock(&snapshot->lock);
    free(snapshot->frames[0]);
    free(snapshot->frames[1]);
    snapshot->frames[0] = NULL;
    snapshot->frames[1] = NULL;
    snapshot->capacities[0] = 0;
    snapshot->capacities[1] = 0;
    snapshot->ready = false;
    pthread_mutex_unlock(&snapshot->lock);
    pthread_mutex_destroy(&snapshot->lock);
    memset(snapshot, 0, sizeof(*snapshot));
}

int onios_aarch64_frame_snapshot_resize(
    struct onios_aarch64_frame_snapshot *snapshot,
    int width, int height, int source_stride,
    enum onios_aarch64_frame_format format,
    const uint8_t *source)
{
    if (!snapshot) {
        return -1;
    }
    pthread_mutex_lock(&snapshot->lock);
    int result = resize_locked(snapshot, width, height, source_stride,
                               format, source);
    pthread_mutex_unlock(&snapshot->lock);
    return result;
}

int onios_aarch64_frame_snapshot_update(
    struct onios_aarch64_frame_snapshot *snapshot,
    int width, int height, int source_stride,
    enum onios_aarch64_frame_format format,
    const uint8_t *source, int x, int y, int region_width,
    int region_height)
{
    if (!snapshot) {
        return -1;
    }
    pthread_mutex_lock(&snapshot->lock);
    size_t packed_stride, bytes;
    if (format != ONIOS_AARCH64_FRAME_FORMAT_XRGB8888 || !source ||
        source_stride < 0 ||
        (size_t)source_stride < (size_t)(width > 0 ? width : 1) *
                                    SNAPSHOT_BYTES_PER_PIXEL ||
        !packed_layout(width, height, &packed_stride, &bytes)) {
        int result = snapshot_fail(snapshot, -3);
        pthread_mutex_unlock(&snapshot->lock);
        return result;
    }
    if (!snapshot->ready || snapshot->width != (uint32_t)width ||
        snapshot->height != (uint32_t)height ||
        snapshot->stride != (uint32_t)packed_stride) {
        int result = resize_locked(snapshot, width, height, source_stride,
                                   format, source);
        pthread_mutex_unlock(&snapshot->lock);
        return result;
    }

    if (x < 0) {
        if ((int64_t)x + (int64_t)region_width <= 0) {
            pthread_mutex_unlock(&snapshot->lock);
            return 0;
        }
        region_width += x;
        x = 0;
    }
    if (y < 0) {
        if ((int64_t)y + (int64_t)region_height <= 0) {
            pthread_mutex_unlock(&snapshot->lock);
            return 0;
        }
        region_height += y;
        y = 0;
    }
    if (region_width <= 0 || region_height <= 0 ||
        x >= width || y >= height) {
        pthread_mutex_unlock(&snapshot->lock);
        return 0;
    }
    if (region_width > width - x) {
        region_width = width - x;
    }
    if (region_height > height - y) {
        region_height = height - y;
    }
    if (region_width <= 0 || region_height <= 0) {
        pthread_mutex_unlock(&snapshot->lock);
        return 0;
    }

    size_t row_bytes =
        (size_t)region_width * SNAPSHOT_BYTES_PER_PIXEL;
    for (int row = 0; row < region_height; ++row) {
        size_t source_offset =
            (size_t)(y + row) * (size_t)source_stride +
            (size_t)x * SNAPSHOT_BYTES_PER_PIXEL;
        size_t destination_offset =
            (size_t)(y + row) * packed_stride +
            (size_t)x * SNAPSHOT_BYTES_PER_PIXEL;
        memcpy(snapshot->frames[0] + destination_offset,
               source + source_offset, row_bytes);
        memcpy(snapshot->frames[1] + destination_offset,
               source + source_offset, row_bytes);
    }
    snapshot->published ^= 1u;
    snapshot->serial++;
    snapshot->last_error = 0;
    pthread_mutex_unlock(&snapshot->lock);
    return 0;
}

int onios_aarch64_frame_snapshot_clear(
    struct onios_aarch64_frame_snapshot *snapshot)
{
    if (!snapshot) {
        return -1;
    }
    pthread_mutex_lock(&snapshot->lock);
    snapshot->ready = false;
    snapshot->serial++;
    pthread_mutex_unlock(&snapshot->lock);
    return 0;
}

int onios_aarch64_frame_snapshot_info(
    struct onios_aarch64_frame_snapshot *snapshot,
    uint32_t *width, uint32_t *height, uint32_t *stride,
    uint32_t *serial)
{
    if (!snapshot) {
        return -1;
    }
    pthread_mutex_lock(&snapshot->lock);
    if (!snapshot->ready) {
        pthread_mutex_unlock(&snapshot->lock);
        return -1;
    }
    if (width) {
        *width = snapshot->width;
    }
    if (height) {
        *height = snapshot->height;
    }
    if (stride) {
        *stride = snapshot->stride;
    }
    if (serial) {
        *serial = snapshot->serial;
    }
    pthread_mutex_unlock(&snapshot->lock);
    return 0;
}

int onios_aarch64_frame_snapshot_copy(
    struct onios_aarch64_frame_snapshot *snapshot,
    void *destination, size_t capacity,
    uint32_t *width, uint32_t *height, uint32_t *stride,
    uint32_t *serial)
{
    if (!snapshot || !destination) {
        return -3;
    }
    pthread_mutex_lock(&snapshot->lock);
    if (!snapshot->ready) {
        pthread_mutex_unlock(&snapshot->lock);
        return -1;
    }
    size_t bytes = snapshot->capacities[snapshot->published];
    if (capacity < bytes) {
        pthread_mutex_unlock(&snapshot->lock);
        return -2;
    }
    memcpy(destination, snapshot->frames[snapshot->published], bytes);
    if (width) {
        *width = snapshot->width;
    }
    if (height) {
        *height = snapshot->height;
    }
    if (stride) {
        *stride = snapshot->stride;
    }
    if (serial) {
        *serial = snapshot->serial;
    }
    pthread_mutex_unlock(&snapshot->lock);
    return bytes <= (size_t)INT_MAX ? (int)bytes : INT_MAX;
}
