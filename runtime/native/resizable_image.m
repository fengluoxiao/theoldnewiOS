/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
#import <UIKit/UIKit.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

// Only pixel data crosses this boundary, never guest executable code or objects.
int oldnewios_image_raster(const uint8_t *input, uint32_t w, uint32_t h,
                          float imageScale, int orientation, const float *caps, int mode,
                          float width, float height, float scale, uint8_t *output, size_t length) {
    @autoreleasepool {
        if (!input || !output || !w || !h || !isfinite(imageScale) || imageScale<=0 ||
            !isfinite(scale) || scale<=0 || !isfinite(width) || !isfinite(height) || width<=0 || height<=0) return 0;
        size_t ow=(size_t)ceil(width*scale), oh=(size_t)ceil(height*scale);
        if (!ow || !oh || ow>SIZE_MAX/4 || oh>SIZE_MAX/(ow*4) || length<ow*oh*4) return 0;
        CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();
        CGDataProviderRef provider=CGDataProviderCreateWithData(NULL,input,(size_t)w*h*4,NULL);
        CGImageRef source=CGImageCreate(w,h,8,32,(size_t)w*4,colors,
            kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast,provider,NULL,false,kCGRenderingIntentDefault);
        CGDataProviderRelease(provider);
        if (!source) {CGColorSpaceRelease(colors);return 0;}
        UIImage *image=[UIImage imageWithCGImage:source scale:imageScale orientation:(UIImageOrientation)orientation];
        CGImageRelease(source);
        if (caps) image=[image resizableImageWithCapInsets:UIEdgeInsetsMake(caps[0],caps[1],caps[2],caps[3]) resizingMode:(UIImageResizingMode)mode];
        UIGraphicsBeginImageContextWithOptions(CGSizeMake(width,height),NO,scale);
        CGContextRef draw=UIGraphicsGetCurrentContext();
        if (!draw) {CGColorSpaceRelease(colors);return 0;}
        CGContextSetInterpolationQuality(draw,kCGInterpolationNone);
        [image drawInRect:CGRectMake(0,0,width,height)];
        UIImage *result=UIGraphicsGetImageFromCurrentImageContext();
        CGContextRef bitmap=CGBitmapContextCreate(output,ow,oh,8,ow*4,colors,
            kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast);
        if (bitmap && result.CGImage) {
            memset(output,0,ow*oh*4);
            // The UIKit snapshot already has top-first CGImage storage. Drawing
            // into this bitmap's default CTM preserves it; another flip inverted it.
            CGContextSetBlendMode(bitmap,kCGBlendModeCopy);
            CGContextDrawImage(bitmap,CGRectMake(0,0,ow,oh),result.CGImage);
        }
        int ok=bitmap && result.CGImage;
        if (bitmap) CGContextRelease(bitmap);
        UIGraphicsEndImageContext();CGColorSpaceRelease(colors);
        return ok;
    }
}
