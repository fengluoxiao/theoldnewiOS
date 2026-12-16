/* GPL-2.0-or-later. Bounded immutable pixel leases shared with CoreGraphics. */
#ifndef FIRMWARE_FRAME_POOL_H
#define FIRMWARE_FRAME_POOL_H
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#define FIRMWARE_FRAME_SLOTS 3
typedef struct { atomic_bool busy; void *bytes; size_t capacity; } FirmwareFrameSlot;
typedef struct { FirmwareFrameSlot slots[FIRMWARE_FRAME_SLOTS]; } FirmwareFramePool;
static FirmwareFrameSlot *FirmwareFrameAcquire(FirmwareFramePool *pool, size_t bytes)
{
    if (!bytes || bytes > 64u * 1024 * 1024) return NULL;
    for (unsigned i = 0; i < FIRMWARE_FRAME_SLOTS; i++) {
        FirmwareFrameSlot *slot = &pool->slots[i];
        bool expected = false;
        if (!atomic_compare_exchange_strong_explicit(&slot->busy, &expected, true,
            memory_order_acquire, memory_order_relaxed)) continue;
        if (slot->capacity < bytes) {
            void *p = realloc(slot->bytes, bytes);
            if (!p) { atomic_store_explicit(&slot->busy, false, memory_order_release); return NULL; }
            slot->bytes = p; slot->capacity = bytes;
        }
        return slot;
    }
    return NULL;
}
static void FirmwareFrameRelease(FirmwareFrameSlot *slot)
{
    atomic_store_explicit(&slot->busy, false, memory_order_release);
}
static void FirmwareFrameProviderRelease(void *info, const void *bytes, size_t size)
{
    FirmwareFrameRelease(info);
}
#endif
