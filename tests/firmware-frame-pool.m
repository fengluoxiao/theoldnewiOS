/* Offline CoreGraphics ownership check on Xcode host, not iOS behavior. */
#import <CoreGraphics/CoreGraphics.h>
#include <assert.h>
#include <string.h>
#include "../firmware/ios/FramePool.h"
int main(void)
{
    /* The guest LCD publishes x8r8g8b8: little-endian B,G,R,X with X unused.
     * The host CGImage must ignore X instead of treating zero as premultiplied
     * alpha, which makes every otherwise bright guest pixel transparent. */
    uint8_t bgrx[] = {0x33, 0x22, 0x11, 0x00};
    CGDataProviderRef pixelProvider = CGDataProviderCreateWithData(NULL, bgrx, sizeof(bgrx), NULL);
    assert(pixelProvider);
    CGColorSpaceRef rgb = CGColorSpaceCreateDeviceRGB();
    CGImageRef guestPixel = CGImageCreate(1, 1, 8, 32, 4, rgb,
        kCGBitmapByteOrder32Little | kCGImageAlphaNoneSkipFirst,
        pixelProvider, NULL, false, kCGRenderingIntentDefault);
    assert(guestPixel);
    uint8_t rgba[4] = {0};
    CGContextRef bitmap = CGBitmapContextCreate(rgba, 1, 1, 8, 4, rgb,
        kCGBitmapByteOrder32Big | kCGImageAlphaPremultipliedLast);
    assert(bitmap);
    CGContextSetBlendMode(bitmap, kCGBlendModeCopy);
    CGContextDrawImage(bitmap, CGRectMake(0, 0, 1, 1), guestPixel);
    assert(rgba[0] == 0x11 && rgba[1] == 0x22 && rgba[2] == 0x33 && rgba[3] == 0xff);
    CGContextRelease(bitmap); CGImageRelease(guestPixel);
    CGDataProviderRelease(pixelProvider); CGColorSpaceRelease(rgb);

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
