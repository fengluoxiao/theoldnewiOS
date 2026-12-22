/*
 * Thread-safe, packed BGRX frame snapshot used by the embedded AArch64
 * display adapter.  This file has no QEMU dependency so its overflow,
 * stride and double-buffer behavior can be tested on the host.
 */
#ifndef ONIOS_AARCH64_FRAME_SNAPSHOT_H
#define ONIOS_AARCH64_FRAME_SNAPSHOT_H

#include <pthread.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

enum onios_aarch64_frame_format {
    ONIOS_AARCH64_FRAME_FORMAT_XRGB8888 = 1,
};

struct onios_aarch64_frame_snapshot {
    pthread_mutex_t lock;
    uint8_t *frames[2];
    size_t capacities[2];
    uint32_t width;
    uint32_t height;
    uint32_t stride;
    uint32_t serial;
    unsigned published;
    bool ready;
    int last_error;
};

/* Initialize/destroy the mutex and release both snapshot buffers. */
int onios_aarch64_frame_snapshot_init(
    struct onios_aarch64_frame_snapshot *snapshot);
void onios_aarch64_frame_snapshot_destroy(
    struct onios_aarch64_frame_snapshot *snapshot);

/*
 * Publish a new complete surface.  Rows are packed to width * 4 bytes in both
 * internal buffers even when source_stride contains padding.
 */
int onios_aarch64_frame_snapshot_resize(
    struct onios_aarch64_frame_snapshot *snapshot,
    int width, int height, int source_stride,
    enum onios_aarch64_frame_format format,
    const uint8_t *source);

/*
 * Copy a dirty rectangle into both buffers and atomically publish it.
 * Coordinates are in surface pixels.  The source may have row padding.
 */
int onios_aarch64_frame_snapshot_update(
    struct onios_aarch64_frame_snapshot *snapshot,
    int width, int height, int source_stride,
    enum onios_aarch64_frame_format format,
    const uint8_t *source, int x, int y, int region_width,
    int region_height);

/* Invalidate a frame without destroying the mutex/buffers. */
int onios_aarch64_frame_snapshot_clear(
    struct onios_aarch64_frame_snapshot *snapshot);

/*
 * Read the published layout or copy it while no writer can modify the active
 * buffer.  Info/copy return 0 / the number of bytes copied on success.
 */
int onios_aarch64_frame_snapshot_info(
    struct onios_aarch64_frame_snapshot *snapshot,
    uint32_t *width, uint32_t *height, uint32_t *stride,
    uint32_t *serial);
int onios_aarch64_frame_snapshot_copy(
    struct onios_aarch64_frame_snapshot *snapshot,
    void *destination, size_t capacity,
    uint32_t *width, uint32_t *height, uint32_t *stride,
    uint32_t *serial);

#ifdef __cplusplus
}
#endif
#endif
