/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
#import <UIKit/UIKit.h>
#import <CoreImage/CoreImage.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

// Effects operate on normalized, premultiplied RGBA. Clamp before blurring
// and crop afterwards so transparent edges do not darken album backgrounds.
int oldnewios_image_effect(const uint8_t *input,uint32_t w,uint32_t h,float scale,
                          const float *p,uint8_t *output,size_t length) {
    if(!input||!output||!p||!w||!h||w>SIZE_MAX/4||h>SIZE_MAX/((size_t)w*4)||
       length<(size_t)w*h*4||!isfinite(scale)||scale<=0)return 0;
    @autoreleasepool {
        static CIContext *context;static dispatch_once_t once;
        dispatch_once(&once,^{context=[CIContext contextWithOptions:@{kCIContextCacheIntermediates:@NO}];});
        CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();
        NSData *data=[NSData dataWithBytesNoCopy:(void *)input length:(size_t)w*h*4 freeWhenDone:NO];
        CIImage *image=[CIImage imageWithBitmapData:data bytesPerRow:(size_t)w*4 size:CGSizeMake(w,h) format:kCIFormatRGBA8 colorSpace:colors];
        CGRect extent=CGRectMake(0,0,w,h);
        if(p[0]>0)image=[[[image imageByClampingToExtent] imageByApplyingFilter:@"CIGaussianBlur" withInputParameters:@{kCIInputRadiusKey:@(p[0]*scale)}] imageByCroppingToRect:extent];
        if(p[1]!=1)image=[image imageByApplyingFilter:@"CIColorControls" withInputParameters:@{kCIInputSaturationKey:@(p[1])}];
        CGImageRef processed=[context createCGImage:image fromRect:extent format:kCIFormatRGBA8 colorSpace:colors];
        CGContextRef bitmap=processed?CGBitmapContextCreate(output,w,h,8,(size_t)w*4,colors,kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast):NULL;
        if(bitmap){
            CGContextDrawImage(bitmap,extent,processed);
            if(p[3]>0){CGContextSetGrayFillColor(bitmap,p[2],p[3]);CGContextFillRect(bitmap,extent);}
            if(p[7]>0){CGContextSetRGBFillColor(bitmap,p[4],p[5],p[6],p[7]);CGContextFillRect(bitmap,extent);}
            if(p[11]>0){CGContextSetBlendMode(bitmap,kCGBlendModeMultiply);CGContextSetFillColorWithColor(bitmap,[UIColor colorWithHue:p[8] saturation:p[9] brightness:p[10] alpha:p[11]].CGColor);CGContextFillRect(bitmap,extent);}
            if(p[13]>0){CGContextSetBlendMode(bitmap,kCGBlendModeColorBurn);CGContextSetGrayFillColor(bitmap,p[12],p[13]);CGContextFillRect(bitmap,extent);}
        }
        if(processed)CGImageRelease(processed);
        if(bitmap)CGContextRelease(bitmap);
        CGColorSpaceRelease(colors);
        return bitmap!=NULL;
    }
}

// Only pixel data crosses this boundary, never guest executable code or objects.
int oldnewios_image_layout_direction(void) {
    return [UIView userInterfaceLayoutDirectionForSemanticContentAttribute:UISemanticContentAttributeUnspecified]==UIUserInterfaceLayoutDirectionRightToLeft;
}
int oldnewios_image_raster(const uint8_t *input, uint32_t w, uint32_t h,
                          float imageScale, int orientation, const float *caps, int mode, int mirror,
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
        CGContextRef bitmap=CGBitmapContextCreate(output,ow,oh,8,ow*4,colors,
            kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast);
        if (bitmap) {
            memset(output,0,ow*oh*4);
            CGContextTranslateCTM(bitmap,0,oh);CGContextScaleCTM(bitmap,scale,-scale);
            if(mirror){CGContextTranslateCTM(bitmap,width,0);CGContextScaleCTM(bitmap,-1,1);}
            CGContextSetInterpolationQuality(bitmap,kCGInterpolationNone);
            UIGraphicsPushContext(bitmap);
            [image drawInRect:CGRectMake(0,0,width,height)];
            UIGraphicsPopContext();
        }
        int ok=bitmap!=NULL;
        if (bitmap) CGContextRelease(bitmap);
        CGColorSpaceRelease(colors);
        return ok;
    }
}

// Common Quartz operations on the existing guest pixel buffer. No canvas copy.
// Unsupported native formats return 0 before touching the buffer.
int oldnewios_bitmap_draw(uint8_t *pixels,uint32_t width,uint32_t height,uint32_t row,
                         uint32_t bits,uint32_t info,int gray,const float *state,
                         const float *rect,int blend,int interpolation,int operation,
                         const uint8_t *source,uint32_t sourceWidth,uint32_t sourceHeight) {
    @autoreleasepool {
        CGColorSpaceRef space=(info&31)==kCGImageAlphaOnly?NULL:(gray?CGColorSpaceCreateDeviceGray():CGColorSpaceCreateDeviceRGB());
        CGContextRef context=CGBitmapContextCreate(pixels,width,height,bits,row,space,info);
        if(space)CGColorSpaceRelease(space);
        if(!context)return 0;
        CGContextConcatCTM(context,CGAffineTransformMake(state[0],state[1],state[2],state[3],state[4],state[5]));
        CGContextSetAlpha(context,state[10]);CGContextSetBlendMode(context,(CGBlendMode)blend);
        CGContextSetInterpolationQuality(context,(CGInterpolationQuality)interpolation);
        CGRect destination=CGRectMake(rect[0],rect[1],rect[2],rect[3]);
        if(operation==2)CGContextClearRect(context,destination);
        else if(operation==1) {
            CGContextSetRGBFillColor(context,state[6],state[7],state[8],state[9]);
            CGContextFillRect(context,destination);
        }else {
            CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();
            CGDataProviderRef provider=CGDataProviderCreateWithData(NULL,source,(size_t)sourceWidth*sourceHeight*4,NULL);
            CGImageRef image=CGImageCreate(sourceWidth,sourceHeight,8,32,(size_t)sourceWidth*4,colors,
                kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast,provider,NULL,false,kCGRenderingIntentDefault);
            if(image)CGContextDrawImage(context,destination,image);
            if(image)CGImageRelease(image);
            CGDataProviderRelease(provider);CGColorSpaceRelease(colors);
        }
        CGContextRelease(context);return 1;
    }
}
