/* Offline CoreGraphics ownership check on Xcode host, not iOS behavior. */
#import <CoreGraphics/CoreGraphics.h>
#include <assert.h>
#include <string.h>
#include "../firmware/ios/FramePool.h"
int main(void)
{
    FirmwareFramePool pool = {0};
    CGDataProviderRef held[FIRMWARE_FRAME_SLOTS];
    for (unsigned i = 0; i < FIRMWARE_FRAME_SLOTS; i++) {
        FirmwareFrameSlot *slot = FirmwareFrameAcquire(&pool, 128);
        assert(slot); memset(slot->bytes, 10+i, 128);
        held[i] = CGDataProviderCreateWithData(slot, slot->bytes, 128, FirmwareFrameProviderRelease);
        assert(held[i]);
    }
    assert(!FirmwareFrameAcquire(&pool, 128));
    CGDataProviderRelease(held[1]);
    FirmwareFrameSlot *grown = FirmwareFrameAcquire(&pool, 8192);
    assert(grown && grown->capacity >= 8192); memset(grown->bytes, 55, 8192);
    for (unsigned i = 0; i < FIRMWARE_FRAME_SLOTS; i+=2) {
        CFDataRef copy = CGDataProviderCopyData(held[i]);
        assert(CFDataGetLength(copy) == 128);
        for (unsigned j = 0; j < 128; j++) assert(CFDataGetBytePtr(copy)[j] == 10+i);
        CFRelease(copy); CGDataProviderRelease(held[i]);
    }
    FirmwareFrameRelease(grown);
    assert(!FirmwareFrameAcquire(&pool, SIZE_MAX));
    for (unsigned i = 0; i < FIRMWARE_FRAME_SLOTS; i++) free(pool.slots[i].bytes);
    return 0;
}
