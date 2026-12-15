/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
// UIKit owns the control's rendering. This adapter transports guest images,
// states and geometry, including intentional empty images and subclass rects.
#import <UIKit/UIKit.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
static CGRect rect(NSArray *a){return CGRectMake([a[0]doubleValue],[a[1]doubleValue],[a[2]doubleValue],[a[3]doubleValue]);}
static NSArray *rectArray(CGRect r){return @[@(r.origin.x),@(r.origin.y),@(r.size.width),@(r.size.height)];}
static UIImage *image(NSDictionary *r){
    if(!r)return nil;if([r[@"empty"]boolValue])return [UIImage new];
    NSData *pixels=r[@"pixels"];size_t w=[r[@"width"]unsignedIntegerValue],h=[r[@"height"]unsignedIntegerValue];CGFloat scale=[r[@"scale"]doubleValue];
    if(![pixels isKindOfClass:NSData.class]||!w||!h||w>SIZE_MAX/4||h>SIZE_MAX/(w*4)||pixels.length<w*h*4||!isfinite(scale)||scale<=0)return nil;
    CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();CGDataProviderRef provider=CGDataProviderCreateWithCFData((__bridge CFDataRef)pixels);
    CGImageRef cg=CGImageCreate(w,h,8,32,w*4,colors,kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big,provider,NULL,NO,kCGRenderingIntentDefault);
    UIImage *result=cg?[UIImage imageWithCGImage:cg scale:scale orientation:UIImageOrientationUp]:nil;
    if(cg)CGImageRelease(cg);CGDataProviderRelease(provider);CGColorSpaceRelease(colors);
    NSArray *caps=r[@"caps"];
    if(result&&caps.count==4)result=[result resizableImageWithCapInsets:UIEdgeInsetsMake([caps[0]doubleValue],[caps[1]doubleValue],[caps[2]doubleValue],[caps[3]doubleValue]) resizingMode:[r[@"resizing"]intValue]];
    return result;
}
static UIColor *color(NSArray *r){return r.count==4?[UIColor colorWithRed:[r[0]doubleValue] green:[r[1]doubleValue] blue:[r[2]doubleValue] alpha:[r[3]doubleValue]]:nil;}
@interface ONTranslatedSlider:UISlider
@property(nonatomic,strong) NSArray *guestTrack;
@property(nonatomic,strong) NSArray *guestThumb;
@property(nonatomic,strong) NSArray *guestMinimumValue;
@property(nonatomic,strong) NSArray *guestMaximumValue;
@end
@implementation ONTranslatedSlider
- (CGRect)trackRectForBounds:(CGRect)bounds{return self.guestTrack?rect(self.guestTrack):[super trackRectForBounds:bounds];}
- (CGRect)thumbRectForBounds:(CGRect)bounds trackRect:(CGRect)trackRect value:(float)value{return self.guestThumb&&value==self.value?rect(self.guestThumb):[super thumbRectForBounds:bounds trackRect:trackRect value:value];}
- (CGRect)minimumValueImageRectForBounds:(CGRect)bounds{return self.guestMinimumValue?rect(self.guestMinimumValue):[super minimumValueImageRectForBounds:bounds];}
- (CGRect)maximumValueImageRectForBounds:(CGRect)bounds{return self.guestMaximumValue?rect(self.guestMaximumValue):[super maximumValueImageRectForBounds:bounds];}
@end
void *oldnewios_slider_copy(const uint8_t *input,size_t length,size_t *outputLength){
    if(outputLength)*outputLength=0;if(!input||!outputLength)return NULL;
    @autoreleasepool{
        NSDictionary *r=[NSPropertyListSerialization propertyListWithData:[NSData dataWithBytes:input length:length] options:NSPropertyListImmutable format:NULL error:NULL];
        if(![r isKindOfClass:NSDictionary.class])return NULL;
        __block NSData *encoded=nil;
        void(^work)(void)=^{@autoreleasepool{@try{
            NSArray *b=r[@"bounds"];if(b.count!=4)return;CGRect bounds=rect(b);
            if(!isfinite(bounds.origin.x)||!isfinite(bounds.origin.y)||!isfinite(bounds.size.width)||!isfinite(bounds.size.height)||bounds.size.width<0||bounds.size.height<0)return;
            ONTranslatedSlider *slider=[[ONTranslatedSlider alloc]initWithFrame:CGRectMake(0,0,bounds.size.width,bounds.size.height)];slider.bounds=bounds;
            // Legacy UIKit predates automatic dark appearance. App-supplied
            // tints and images still override this inherited legacy trait.
            slider.overrideUserInterfaceStyle=UIUserInterfaceStyleLight;
            slider.semanticContentAttribute=[r[@"direction"]intValue]==1?UISemanticContentAttributeForceRightToLeft:UISemanticContentAttributeForceLeftToRight;
            slider.minimumValue=[r[@"minimum"]floatValue];slider.maximumValue=[r[@"maximum"]floatValue];slider.value=[r[@"value"]floatValue];
            UIControlState state=[r[@"state"]unsignedIntegerValue];slider.enabled=!(state&UIControlStateDisabled);slider.highlighted=(state&UIControlStateHighlighted)!=0;slider.selected=(state&UIControlStateSelected)!=0;
            if([r[@"tint"]isKindOfClass:NSArray.class])slider.tintColor=color(r[@"tint"]);
            NSDictionary *images=r[@"images"];
            for(NSDictionary *operation in r[@"operations"]){
                NSInteger kind=[operation[@"kind"]integerValue];UIControlState controlState=[operation[@"state"]unsignedIntegerValue];
                id value=operation[@"value"];
                if([operation[@"tint"]boolValue]){if(controlState!=UIControlStateNormal&&controlState!=state)continue;UIColor *tint=[value isKindOfClass:NSArray.class]?color(value):nil;
                    if(kind==0)slider.minimumTrackTintColor=tint;else if(kind==1)slider.maximumTrackTintColor=tint;else slider.thumbTintColor=tint;
                }else{UIImage *art=image(value);if(kind==0)[slider setMinimumTrackImage:art forState:controlState];else if(kind==1)[slider setMaximumTrackImage:art forState:controlState];else [slider setThumbImage:art forState:controlState];}
            }
            slider.minimumValueImage=image(images[@"minimumValue"]);slider.maximumValueImage=image(images[@"maximumValue"]);
            slider.guestTrack=r[@"trackOverride"];slider.guestThumb=r[@"thumbOverride"];
            slider.guestMinimumValue=r[@"minimumValueOverride"];slider.guestMaximumValue=r[@"maximumValueOverride"];
            [slider setNeedsLayout];[slider layoutIfNeeded];[slider.layer displayIfNeeded];
            CGRect track=[slider trackRectForBounds:bounds];
            CGRect thumb=[slider thumbRectForBounds:bounds trackRect:track value:slider.value];
            NSArray *p=r[@"proposed"];CGSize fit=[slider sizeThatFits:p.count==2?CGSizeMake([p[0]doubleValue],[p[1]doubleValue]):CGSizeZero];
            NSMutableDictionary *out=[@{@"track":rectArray(track),@"thumb":rectArray(thumb),@"minimumValue":rectArray([slider minimumValueImageRectForBounds:bounds]),@"maximumValue":rectArray([slider maximumValueImageRectForBounds:bounds]),@"fitting":@[@(fit.width),@(fit.height)]}mutableCopy];
            if([r[@"render"]boolValue]&&bounds.size.width>0&&bounds.size.height>0){
                CGFloat scale=[r[@"scale"]doubleValue];if(!isfinite(scale)||scale<=0)return;
                CGFloat pixelWidth=ceil(bounds.size.width*scale),pixelHeight=ceil(bounds.size.height*scale);
                if(!isfinite(pixelWidth)||!isfinite(pixelHeight)||pixelWidth<=0||pixelHeight<=0||pixelWidth>16384||pixelHeight>16384)return;
                size_t w=(size_t)pixelWidth,h=(size_t)pixelHeight;
                if(w>SIZE_MAX/4||h>SIZE_MAX/(w*4)||w*h*4>256*1024*1024)return;
                UIGraphicsImageRendererFormat *format=[UIGraphicsImageRendererFormat defaultFormat];format.scale=scale;format.opaque=NO;format.preferredRange=UIGraphicsImageRendererFormatRangeStandard;
                UIImage *result=[[[UIGraphicsImageRenderer alloc]initWithBounds:bounds format:format]imageWithActions:^(UIGraphicsImageRendererContext *context){[slider.layer renderInContext:context.CGContext];}];
                if(!result.CGImage)return;
                NSMutableData *pixels=[NSMutableData dataWithLength:w*h*4];CGColorSpaceRef colors=CGColorSpaceCreateDeviceRGB();
                CGContextRef bitmap=CGBitmapContextCreate(pixels.mutableBytes,w,h,8,w*4,colors,kCGImageAlphaPremultipliedLast|kCGBitmapByteOrder32Big);
                if(bitmap){CGContextTranslateCTM(bitmap,0,h);CGContextScaleCTM(bitmap,1,-1);CGContextDrawImage(bitmap,CGRectMake(0,0,w,h),result.CGImage);CGContextRelease(bitmap);out[@"pixels"]=pixels;out[@"width"]=@(w);out[@"height"]=@(h);}
                CGColorSpaceRelease(colors);
            }
            encoded=[NSPropertyListSerialization dataWithPropertyList:out format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
        }@catch(NSException *exception){NSLog(@"[HOST-CONTROL] UISlider: %@",exception.reason);}}};
        if(NSThread.isMainThread)work();else dispatch_sync(dispatch_get_main_queue(),work);
        if(!encoded.length)return NULL;void *copy=malloc(encoded.length);if(!copy)return NULL;memcpy(copy,encoded.bytes,encoded.length);*outputLength=encoded.length;return copy;
    }
}
void oldnewios_control_free(void *p){free(p);}
