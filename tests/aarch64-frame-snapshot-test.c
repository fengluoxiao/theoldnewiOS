#include "aarch64_frame_snapshot.h"

#include <assert.h>
#include <limits.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdint.h>
#include <string.h>

enum {
    CONCURRENT_WIDTH = 64,
    CONCURRENT_HEIGHT = 32,
    CONCURRENT_BYTES = CONCURRENT_WIDTH * CONCURRENT_HEIGHT * 4,
};

struct reader_state {
    struct onios_aarch64_frame_snapshot *snapshot;
    uint32_t first_pixel;
    uint32_t second_pixel;
    atomic_bool stop;
    atomic_bool failed;
    atomic_uint reads;
};

static void *reader_thread(void *opaque)
{
    struct reader_state *state = (struct reader_state *)opaque;
    uint8_t frame[CONCURRENT_BYTES];
    while (!atomic_load_explicit(&state->stop, memory_order_relaxed)) {
        uint32_t width = 0, height = 0, stride = 0, serial = 0;
        int copied = onios_aarch64_frame_snapshot_copy(
            state->snapshot, frame, sizeof(frame),
            &width, &height, &stride, &serial);
        if (copied < 0) {
            continue;
        }
        if (copied != (int)CONCURRENT_BYTES ||
            width != (uint32_t)CONCURRENT_WIDTH ||
            height != (uint32_t)CONCURRENT_HEIGHT ||
            stride != (uint32_t)CONCURRENT_WIDTH * 4u) {
            atomic_store(&state->failed, true);
            return NULL;
        }
        uint32_t pixel = 0;
        memcpy(&pixel, frame, sizeof(pixel));
        if (pixel != state->first_pixel && pixel != state->second_pixel) {
            atomic_store(&state->failed, true);
            return NULL;
        }
        for (size_t offset = sizeof(pixel); offset < sizeof(frame);
             offset += sizeof(pixel)) {
            uint32_t current = 0;
            memcpy(&current, frame + offset, sizeof(current));
            if (current != pixel) {
                atomic_store(&state->failed, true);
                return NULL;
            }
        }
        atomic_fetch_add_explicit(&state->reads, 1, memory_order_relaxed);
    }
    return NULL;
}

int main(void)
{
    struct onios_aarch64_frame_snapshot snapshot;
    uint8_t destination[64];
    uint32_t width = 0, height = 0, stride = 0, serial = 0;

    assert(onios_aarch64_frame_snapshot_init(&snapshot) == 0);
    assert(onios_aarch64_frame_snapshot_info(
               &snapshot, &width, &height, &stride, &serial) < 0);

    /* Source rows have four bytes of padding; published rows must not. */
    const uint8_t first[32] = {
        1, 2, 3, 4, 5, 6, 7, 8, 15, 15, 15, 15,
        9, 10, 11, 12, 13, 14, 15, 16, 15, 15, 15, 15,
        17, 18, 19, 20, 21, 22, 23, 24,
    };
    assert(onios_aarch64_frame_snapshot_resize(
               &snapshot, 2, 2, 12,
               ONIOS_AARCH64_FRAME_FORMAT_XRGB8888, first) == 0);
    assert(onios_aarch64_frame_snapshot_info(
               &snapshot, &width, &height, &stride, &serial) == 0);
    assert(width == 2 && height == 2 && stride == 8 && serial == 1);
    assert(onios_aarch64_frame_snapshot_copy(
               &snapshot, destination, sizeof(destination),
               &width, &height, &stride, &serial) == 16);
    const uint8_t packed_first[16] = {
        1, 2, 3, 4, 5, 6, 7, 8,
        9, 10, 11, 12, 13, 14, 15, 16,
    };
    assert(memcmp(destination, packed_first, sizeof(packed_first)) == 0);

    /* A dirty one-pixel rectangle publishes a complete frame at top-left. */
    uint8_t dirty[32];
    memcpy(dirty, first, sizeof(dirty));
    dirty[16] = 90;
    dirty[17] = 91;
    dirty[18] = 92;
    dirty[19] = 93;
    assert(onios_aarch64_frame_snapshot_update(
               &snapshot, 2, 2, 12,
               ONIOS_AARCH64_FRAME_FORMAT_XRGB8888,
               dirty, 1, 1, 1, 1) == 0);
    assert(onios_aarch64_frame_snapshot_copy(
               &snapshot, destination, sizeof(destination),
               &width, &height, &stride, &serial) == 16);
    assert(serial == 2);
    assert(destination[0] == 1 && destination[4] == 5 &&
           destination[12] == 90 && destination[15] == 93);

    assert(onios_aarch64_frame_snapshot_copy(
               &snapshot, destination, 15, NULL, NULL, NULL, NULL) == -2);
    assert(onios_aarch64_frame_snapshot_resize(
               &snapshot, 2, 2, 12, (enum onios_aarch64_frame_format)99,
               first) < 0);
    assert(onios_aarch64_frame_snapshot_update(
               &snapshot, 2, 2, 12,
               ONIOS_AARCH64_FRAME_FORMAT_XRGB8888,
               dirty, -7, -7, 1, 1) == 0);
    /* Far-positive origins must be rejected before width - x arithmetic. */
    assert(onios_aarch64_frame_snapshot_update(
               &snapshot, 2, 2, 12,
               ONIOS_AARCH64_FRAME_FORMAT_XRGB8888,
               dirty, INT_MAX, 0, 1, 1) == 0);
    assert(onios_aarch64_frame_snapshot_update(
               &snapshot, 2, 2, 12,
               ONIOS_AARCH64_FRAME_FORMAT_XRGB8888,
               dirty, 0, INT_MAX, 1, 1) == 0);
    assert(onios_aarch64_frame_snapshot_info(
               &snapshot, NULL, NULL, NULL, &serial) == 0);
    assert(serial == 2);
    assert(onios_aarch64_frame_snapshot_resize(
               &snapshot, 100000, 100000, 400000,
               ONIOS_AARCH64_FRAME_FORMAT_XRGB8888, first) < 0);
    assert(onios_aarch64_frame_snapshot_clear(&snapshot) == 0);
    assert(onios_aarch64_frame_snapshot_info(
               &snapshot, &width, &height, &stride, &serial) < 0);
    onios_aarch64_frame_snapshot_destroy(&snapshot);

    /* Concurrent copies must never observe a mixture of two dirty updates. */
    uint8_t frame_a[CONCURRENT_BYTES];
    uint8_t frame_b[CONCURRENT_BYTES];
    const uint32_t pixel_a = 0x11223344u;
    const uint32_t pixel_b = 0x55667788u;
    for (size_t offset = 0; offset < sizeof(frame_a); offset += 4) {
        memcpy(frame_a + offset, &pixel_a, 4);
        memcpy(frame_b + offset, &pixel_b, 4);
    }
    assert(onios_aarch64_frame_snapshot_init(&snapshot) == 0);
    assert(onios_aarch64_frame_snapshot_resize(
               &snapshot, CONCURRENT_WIDTH, CONCURRENT_HEIGHT,
               CONCURRENT_WIDTH * 4,
               ONIOS_AARCH64_FRAME_FORMAT_XRGB8888, frame_a) == 0);
    struct reader_state reader;
    reader.snapshot = &snapshot;
    reader.first_pixel = pixel_a;
    reader.second_pixel = pixel_b;
    atomic_init(&reader.stop, false);
    atomic_init(&reader.failed, false);
    atomic_init(&reader.reads, 0);
    pthread_t thread;
    assert(pthread_create(&thread, NULL, reader_thread, &reader) == 0);
    for (unsigned iteration = 0; iteration < 3000; ++iteration) {
        const uint8_t *source = (iteration & 1u) ? frame_b : frame_a;
        assert(onios_aarch64_frame_snapshot_update(
                   &snapshot, CONCURRENT_WIDTH, CONCURRENT_HEIGHT,
                   CONCURRENT_WIDTH * 4,
                   ONIOS_AARCH64_FRAME_FORMAT_XRGB8888, source,
                   0, 0, CONCURRENT_WIDTH, CONCURRENT_HEIGHT) == 0);
        if ((iteration & 63u) == 0) {
            sched_yield();
        }
    }
    atomic_store(&reader.stop, true);
    assert(pthread_join(thread, NULL) == 0);
    assert(!atomic_load(&reader.failed));
    assert(atomic_load(&reader.reads) > 0);
    onios_aarch64_frame_snapshot_destroy(&snapshot);
    return 0;
}
