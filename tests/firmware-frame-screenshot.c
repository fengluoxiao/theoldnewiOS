/* Native macOS decoder for actual simctl screen captures. No guest code. */
#include <CoreFoundation/CoreFoundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <ImageIO/ImageIO.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <stdbool.h>
#include <string.h>

int main(int argc, char **argv)
{
    if (argc != 5) return 2;
    unsigned expected[3];
    for (unsigned i = 0; i < 3; i++) {
        char *end = NULL;
        unsigned long value = strtoul(argv[i + 2], &end, 10);
        if (!end || *end || value > 255) return 2;
        expected[i] = (unsigned)value;
    }
    CFURLRef url = CFURLCreateFromFileSystemRepresentation(NULL,
        (const UInt8 *)argv[1], (CFIndex)strlen(argv[1]), false);
    CGImageSourceRef source = url ? CGImageSourceCreateWithURL(url, NULL) : NULL;
    CGImageRef image = source ? CGImageSourceCreateImageAtIndex(source, 0, NULL) : NULL;
    if (url) CFRelease(url);
    if (source) CFRelease(source);
    if (!image) { fprintf(stderr, "Cannot decode screenshot\n"); return 3; }
    size_t width = CGImageGetWidth(image), height = CGImageGetHeight(image);
    if (width < 320 || height < 480 || width > 8192 || height > 8192) {
        CGImageRelease(image); return 4;
    }
    size_t stride = width * 4;
    uint8_t *bytes = calloc(height, stride);
    CGColorSpaceRef srgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGContextRef bitmap = bytes && srgb ? CGBitmapContextCreate(bytes, width, height,
        8, stride, srgb, kCGBitmapByteOrder32Big | kCGImageAlphaPremultipliedLast) : NULL;
    if (srgb) CGColorSpaceRelease(srgb);
    if (!bitmap) { free(bytes); CGImageRelease(image); return 5; }
    CGContextSetBlendMode(bitmap, kCGBlendModeCopy);
    CGContextDrawImage(bitmap, CGRectMake(0, 0, width, height), image);
    CGContextRelease(bitmap); CGImageRelease(image);
    /* The portrait test host centers its aspect-fit 320x480 guest view. This
     * central rectangle lies inside it, away from safe areas and letterboxes.
     * It checks a real screenshot; the app separately checks every guest pixel. */
    size_t x0 = width * 3 / 10, x1 = width * 7 / 10;
    size_t y0 = height * 4 / 10, y1 = height * 6 / 10;
    size_t matches = 0, tested = (x1 - x0) * (y1 - y0);
    for (size_t y = y0; y < y1; y++) {
        for (size_t x = x0; x < x1; x++) {
            const uint8_t *p = bytes + y * stride + x * 4;
            bool ok = p[3] == 255;
            for (unsigned c = 0; c < 3; c++)
                if (abs((int)p[c] - (int)expected[c]) > 6) ok = false;
            if (ok) matches++;
        }
    }
    free(bytes);
    printf("{\"passed\":%s,\"width\":%zu,\"height\":%zu,"
           "\"tested_pixels\":%zu,\"matching_pixels\":%zu,"
           "\"expected_rgb\":[%u,%u,%u],\"rgb_tolerance\":6,"
           "\"scope\":\"central 40%% width by 20%% height of actual simctl screenshot\"}\n",
           tested && matches == tested ? "true" : "false", width, height,
           tested, matches, expected[0], expected[1], expected[2]);
    return tested && matches == tested ? 0 : 1;
}
