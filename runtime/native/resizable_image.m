/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
#import <UIKit/UIKit.h>
#import <CoreImage/CoreImage.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

static CIContext *image_effect_context(void) {
    static CIContext *context;static dispatch_once_t once;
    dispatch_once(&once,^{context=[CIContext contextWithOptions:@{kCIContextCacheIntermediates:@NO}];});
    return context;
}
int oldnewios_image_focus(const uint8_t *input,uint32_t w,uint32_t h,size_t length,float *rectangles,size_t capacity){
    if(!input||!rectangles||!w||!h||w>SIZE_MAX/4||h>SIZE_MAX/((size_t)w*4)||length<(size_t)w*h*4)return -1;
    @autoreleasepool{@try{
        CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();
        NSData *data=[NSData dataWithBytesNoCopy:(void *)input length:(size_t)w*h*4 freeWhenDone:NO];
        CIImage *image=[CIImage imageWithBitmapData:data bytesPerRow:(size_t)w*4 size:CGSizeMake(w,h) format:kCIFormatRGBA8 colorSpace:colors];
        CGColorSpaceRelease(colors);
        CIDetector *detector=[CIDetector detectorOfType:CIDetectorTypeFace context:image_effect_context() options:@{CIDetectorAccuracy:CIDetectorAccuracyHigh}];
        if(!detector)return -1;
        NSArray<CIFeature *> *features=[detector featuresInImage:image];size_t count=0;
        // The original focus array contains NSValue(normalized CGRect), with
        // y measured from the top of the artwork, not FaceCore's bottom.
        for(CIFeature *feature in features){if(count==capacity)break;CGRect r=feature.bounds;
            rectangles[count*4]=r.origin.x/w;rectangles[count*4+1]=(h-CGRectGetMaxY(r))/h;
            rectangles[count*4+2]=r.size.width/w;rectangles[count*4+3]=r.size.height/h;count++;}
        return (int)count;
    }@catch(NSException *exception){return -1;}}
}
int oldnewios_image_dissolve(const uint8_t *a,uint32_t aw,uint32_t ah,const uint8_t *b,uint32_t bw,uint32_t bh,float t,uint8_t *output,size_t length){
    if(!a||!b||!output||!aw||!ah||!bw||!bh||!isfinite(t)||bw>SIZE_MAX/4||bh>SIZE_MAX/((size_t)bw*4)||length<(size_t)bw*bh*4)return 0;
    @autoreleasepool{@try{
        CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();
        NSData *ad=[NSData dataWithBytesNoCopy:(void *)a length:(size_t)aw*ah*4 freeWhenDone:NO],*bd=[NSData dataWithBytesNoCopy:(void *)b length:(size_t)bw*bh*4 freeWhenDone:NO];
        CIImage *first=[CIImage imageWithBitmapData:ad bytesPerRow:(size_t)aw*4 size:CGSizeMake(aw,ah) format:kCIFormatRGBA8 colorSpace:colors];
        first=[first imageByApplyingTransform:CGAffineTransformMakeScale((double)bw/aw,(double)bh/ah)];
        CIImage *second=[CIImage imageWithBitmapData:bd bytesPerRow:(size_t)bw*4 size:CGSizeMake(bw,bh) format:kCIFormatRGBA8 colorSpace:colors];
        CIImage *result=[first imageByApplyingFilter:@"CIDissolveTransition" withInputParameters:@{kCIInputTargetImageKey:second,kCIInputTimeKey:@(fmaxf(0,fminf(1,t)))}];
        [image_effect_context()render:result toBitmap:output rowBytes:(size_t)bw*4 bounds:CGRectMake(0,0,bw,bh) format:kCIFormatRGBA8 colorSpace:colors];CGColorSpaceRelease(colors);return 1;
    }@catch(NSException *exception){return 0;}}
}
int oldnewios_layer_blend(const uint8_t *source,const uint8_t *destination,uint32_t w,uint32_t h,const char *name,float opacity,uint8_t *output,size_t length){
    if(!source||!destination||!output||!name||!w||!h||!isfinite(opacity)||w>SIZE_MAX/4||h>SIZE_MAX/((size_t)w*4)||length<(size_t)w*h*4)return 0;
    @autoreleasepool{
        NSString *key=[NSString stringWithUTF8String:name];
        static NSDictionary<NSString *,NSNumber *> *modes;static dispatch_once_t once;
        dispatch_once(&once,^{modes=@{@"":@(kCGBlendModeNormal),@"normalBlendMode":@(kCGBlendModeNormal),@"sourceOver":@(kCGBlendModeNormal),@"multiplyBlendMode":@(kCGBlendModeMultiply),@"screenBlendMode":@(kCGBlendModeScreen),@"overlayBlendMode":@(kCGBlendModeOverlay),@"darkenBlendMode":@(kCGBlendModeDarken),@"lightenBlendMode":@(kCGBlendModeLighten),@"colorDodgeBlendMode":@(kCGBlendModeColorDodge),@"colorBurnBlendMode":@(kCGBlendModeColorBurn),@"softLightBlendMode":@(kCGBlendModeSoftLight),@"hardLightBlendMode":@(kCGBlendModeHardLight),@"differenceBlendMode":@(kCGBlendModeDifference),@"exclusionBlendMode":@(kCGBlendModeExclusion),@"hueBlendMode":@(kCGBlendModeHue),@"saturationBlendMode":@(kCGBlendModeSaturation),@"colorBlendMode":@(kCGBlendModeColor),@"luminosityBlendMode":@(kCGBlendModeLuminosity),@"plusD":@(kCGBlendModePlusDarker),@"plusL":@(kCGBlendModePlusLighter),@"plusDarker":@(kCGBlendModePlusDarker),@"plusLighter":@(kCGBlendModePlusLighter),@"sourceIn":@(kCGBlendModeSourceIn),@"sourceOut":@(kCGBlendModeSourceOut),@"sourceAtop":@(kCGBlendModeSourceAtop),@"destinationOver":@(kCGBlendModeDestinationOver),@"destinationIn":@(kCGBlendModeDestinationIn),@"destinationOut":@(kCGBlendModeDestinationOut),@"destinationAtop":@(kCGBlendModeDestinationAtop),@"xor":@(kCGBlendModeXOR),@"copy":@(kCGBlendModeCopy)};});
        NSNumber *mode=modes[key];
        if(!mode){
            // CoreImage supplies additional blend modes which have no Quartz
            // enum, including linearLightBlendMode. Forward the filter name
            // and real image inputs instead of inventing a blend formula.
            if(![key hasSuffix:@"BlendMode"]||key.length<2)return 0;
            NSString *filterName=[@"CI" stringByAppendingString:[[[key substringToIndex:1]uppercaseString]stringByAppendingString:[key substringFromIndex:1]]];
            CIFilter *filter=[CIFilter filterWithName:filterName];if(!filter||![filter.inputKeys containsObject:kCIInputImageKey]||![filter.inputKeys containsObject:kCIInputBackgroundImageKey])return 0;
            CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();
            @try{
                NSData *a=[NSData dataWithBytesNoCopy:(void *)source length:(size_t)w*h*4 freeWhenDone:NO],*b=[NSData dataWithBytesNoCopy:(void *)destination length:(size_t)w*h*4 freeWhenDone:NO];
                CIImage *foreground=[CIImage imageWithBitmapData:a bytesPerRow:(size_t)w*4 size:CGSizeMake(w,h) format:kCIFormatRGBA8 colorSpace:colors];
                CIImage *background=[CIImage imageWithBitmapData:b bytesPerRow:(size_t)w*4 size:CGSizeMake(w,h) format:kCIFormatRGBA8 colorSpace:colors];
                if(opacity!=1)foreground=[foreground imageByApplyingFilter:@"CIColorMatrix" withInputParameters:@{@"inputAVector":[CIVector vectorWithX:0 Y:0 Z:0 W:fmaxf(0,fminf(1,opacity))]}];
                [filter setValue:foreground forKey:kCIInputImageKey];[filter setValue:background forKey:kCIInputBackgroundImageKey];CIImage *result=filter.outputImage;
                if(result)[image_effect_context() render:result toBitmap:output rowBytes:(size_t)w*4 bounds:CGRectMake(0,0,w,h) format:kCIFormatRGBA8 colorSpace:colors];
                CGColorSpaceRelease(colors);return result?1:0;
            }@catch(NSException *exception){CGColorSpaceRelease(colors);return 0;}
        }
        size_t bytes=(size_t)w*h*4;memcpy(output,destination,bytes);
        CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();
        CGContextRef from=CGBitmapContextCreate((void *)source,w,h,8,(size_t)w*4,colors,kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast);
        CGImageRef image=from?CGBitmapContextCreateImage(from):NULL;
        CGContextRef target=CGBitmapContextCreate(output,w,h,8,(size_t)w*4,colors,kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast);
        if(image&&target){CGContextSetBlendMode(target,(CGBlendMode)mode.intValue);CGContextSetAlpha(target,fmaxf(0,fminf(1,opacity)));CGContextDrawImage(target,CGRectMake(0,0,w,h),image);}
        BOOL ok=image&&target;if(target)CGContextRelease(target);if(image)CGImageRelease(image);if(from)CGContextRelease(from);CGColorSpaceRelease(colors);return ok?1:0;
    }
}
int oldnewios_image_gradient(uint32_t w,uint32_t h,const float *colors,uint32_t count,
                            const float *locations,const float *points,uint8_t *output,size_t length) {
    if(!w||!h||!count||!colors||!points||!output||w>SIZE_MAX/4||h>SIZE_MAX/((size_t)w*4)||length<(size_t)w*h*4)return 0;
    for(uint32_t i=0;i<count;i++)if(locations&&(!isfinite(locations[i])||locations[i]<0||locations[i]>1||(i&&locations[i]<locations[i-1])))return 0;
    for(int i=0;i<4;i++)if(!isfinite(points[i]))return 0;
    @autoreleasepool {
        NSMutableData *values=[NSMutableData dataWithLength:(size_t)count*4*sizeof(CGFloat)];
        NSMutableData *stops=locations?[NSMutableData dataWithLength:(size_t)count*sizeof(CGFloat)]:nil;
        CGFloat *components=values.mutableBytes,*offsets=stops.mutableBytes;
        for(uint32_t i=0;i<count;i++){
            for(int c=0;c<4;c++){if(!isfinite(colors[(size_t)i*4+c]))return 0;components[(size_t)i*4+c]=colors[(size_t)i*4+c];}
            if(offsets)offsets[i]=locations[i];
        }
        CGColorSpaceRef space=CGColorSpaceCreateDeviceRGB();
        CGContextRef bitmap=CGBitmapContextCreate(output,w,h,8,(size_t)w*4,space,kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast);
        CGGradientRef gradient=count>1?CGGradientCreateWithColorComponents(space,components,offsets,count):NULL;
        BOOL ok=bitmap&&(gradient||count==1);
        if(ok){
            memset(output,0,(size_t)w*h*4);CGContextTranslateCTM(bitmap,0,h);CGContextScaleCTM(bitmap,1,-1);
            if(count==1){CGContextSetRGBFillColor(bitmap,components[0],components[1],components[2],components[3]);CGContextFillRect(bitmap,CGRectMake(0,0,w,h));}
            else CGContextDrawLinearGradient(bitmap,gradient,CGPointMake(points[0]*w,points[1]*h),CGPointMake(points[2]*w,points[3]*h),kCGGradientDrawsBeforeStartLocation|kCGGradientDrawsAfterEndLocation);
        }
        if(gradient)CGGradientRelease(gradient);if(bitmap)CGContextRelease(bitmap);CGColorSpaceRelease(space);return ok?1:0;
    }
}
int oldnewios_image_average(const uint8_t *input,uint32_t w,uint32_t h,size_t length,float *rgb) {
    if(!input||!rgb||!w||!h||w>SIZE_MAX/4||h>SIZE_MAX/((size_t)w*4)||length<(size_t)w*h*4)return 0;
    @autoreleasepool {
        CGColorSpaceRef colors=CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        @try {
            NSData *data=[NSData dataWithBytesNoCopy:(void *)input length:(size_t)w*h*4 freeWhenDone:NO];
            CIImage *image=[CIImage imageWithBitmapData:data bytesPerRow:(size_t)w*4 size:CGSizeMake(w,h) format:kCIFormatRGBA8 colorSpace:colors];
            CIImage *average=[image imageByApplyingFilter:@"CIAreaAverage" withInputParameters:@{kCIInputExtentKey:[CIVector vectorWithCGRect:CGRectMake(0,0,w,h)]}];
            float rgba[4]={0};
            [image_effect_context() render:average toBitmap:rgba rowBytes:sizeof(rgba) bounds:CGRectMake(0,0,1,1) format:kCIFormatRGBAf colorSpace:colors];
            BOOL valid=isfinite(rgba[3])&&rgba[3]>0;
            for(int i=0;i<3;i++){rgb[i]=valid?rgba[i]/rgba[3]:0;valid=valid&&isfinite(rgb[i]);}
            CGColorSpaceRelease(colors);return valid?1:0;
        } @catch(NSException *exception) {CGColorSpaceRelease(colors);return 0;}
    }
}

// Effects operate on normalized, premultiplied RGBA. Clamp before blurring
// and crop afterwards so transparent edges do not darken album backgrounds.
int oldnewios_image_effect(const uint8_t *input,uint32_t w,uint32_t h,float scale,
                          const float *p,uint8_t *output,size_t length) {
    if(!input||!output||!p||!w||!h||w>SIZE_MAX/4||h>SIZE_MAX/((size_t)w*4)||
       length<(size_t)w*h*4||!isfinite(scale)||scale<=0)return 0;
    @autoreleasepool {
        CIContext *context=image_effect_context();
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
