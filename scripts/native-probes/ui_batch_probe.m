// Independent direct UIKit drawing into the final bitmap (no production raster helper).
#import <UIKit/UIKit.h>
#include <stdint.h>
int oldnewios_ci_image_oracle(const uint8_t *input,int orientation,int mode,int legacy,
                             uint32_t width,uint32_t height,float scale,uint8_t *output,float *metadata) {
    @autoreleasepool {
        CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();
        CGDataProviderRef provider=CGDataProviderCreateWithData(NULL,input,5*4*4,NULL);
        CGImageRef cg=CGImageCreate(5,4,8,32,5*4,colors,kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast,provider,NULL,NO,kCGRenderingIntentDefault);
        UIImage *image=[UIImage imageWithCGImage:cg scale:1 orientation:orientation];
        if (legacy) image=[image stretchableImageWithLeftCapWidth:(legacy-1)%2 topCapHeight:(legacy-1)/2];
        else image=[image resizableImageWithCapInsets:UIEdgeInsetsMake(1,1,1,1) resizingMode:mode];
        metadata[0]=image.capInsets.top;metadata[1]=image.capInsets.left;metadata[2]=image.capInsets.bottom;metadata[3]=image.capInsets.right;metadata[4]=image.resizingMode;
        size_t w=width*scale,h=height*scale;
        CGContextRef context=CGBitmapContextCreate(output,w,h,8,w*4,colors,kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast);
        CGContextTranslateCTM(context,0,h);CGContextScaleCTM(context,scale,-scale);
        CGContextSetInterpolationQuality(context,kCGInterpolationNone);
        UIGraphicsPushContext(context);[image drawInRect:CGRectMake(0,0,width,height)];UIGraphicsPopContext();
        CGContextRelease(context);CGImageRelease(cg);CGDataProviderRelease(provider);CGColorSpaceRelease(colors);
        return 1;
    }
}
