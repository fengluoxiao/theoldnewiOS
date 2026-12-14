// Independent UIKit rendering of the same default-opaque bitmap/image views.
#import <UIKit/UIKit.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
@interface ONAlphaDrawingView : UIView
@end
@implementation ONAlphaDrawingView
- (void)drawRect:(CGRect)rect {
    [[UIColor redColor] setFill];UIRectFill(CGRectMake(12,0,12,36));
    [[UIColor colorWithRed:0 green:0 blue:1 alpha:128.0/255] setFill];
    UIRectFillUsingBlendMode(CGRectMake(24,0,12,36),kCGBlendModeNormal);
}
@end
uint32_t oldnewios_ci_alpha_oracle(uint8_t *output, uint8_t *states, uint32_t count) {
    if (count != 10) return 0;
    @autoreleasepool {
        uint8_t pixels[36*36*4]={0},canvas[36*36*4];
        for(int y=0;y<36;y++)for(int x=12;x<36;x++) {
            uint8_t *p=pixels+(y*36+x)*4;
            if(x<24){p[0]=255;p[3]=255;}else{p[2]=128;p[3]=128;}
        }
        CGColorSpaceRef color=CGColorSpaceCreateDeviceRGB();
        CGDataProviderRef provider=CGDataProviderCreateWithData(NULL,pixels,sizeof pixels,NULL);
        CGImageRef cg=CGImageCreate(36,36,8,32,144,color,kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast,provider,NULL,NO,kCGRenderingIntentDefault);
        UIImageView *image=[[UIImageView alloc] initWithImage:[UIImage imageWithCGImage:cg]];
        image.opaque=YES;
        ONAlphaDrawingView *view=[[ONAlphaDrawingView alloc] initWithFrame:CGRectMake(0,0,36,36)];
        view.opaque=YES;[view setNeedsDisplay];[view.layer displayIfNeeded];
        uint32_t passed=0;
        for(int i=0;i<2;i++) {
            memset(canvas,0,sizeof canvas);
            CGContextRef context=CGBitmapContextCreate(canvas,36,36,8,144,color,kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast);
            CGContextSetRGBFillColor(context,1,1,1,1);CGContextFillRect(context,CGRectMake(0,0,36,36));
            CGContextTranslateCTM(context,0,36);CGContextScaleCTM(context,1,-1);
            [(i?(UIView *)view:(UIView *)image).layer renderInContext:context];CGContextRelease(context);
            for(int j=0;j<3;j++)memcpy(output+i*12+j*4,canvas+(18*36+(6+j*12))*4,4);
            if(output[i*12]==(i?0:255) && output[i*12+1]==(i?0:255) && output[i*12+2]==(i?0:255) &&
               output[i*12+4]==255 && output[i*12+5]==0 && output[i*12+6]==0 &&
               output[i*12+10]>=(i?127:254) && output[i*12+8]>=(i?0:126) && output[i*12+8]<=(i?0:128))passed|=1u<<i;
        }
        for(int mode=0;mode<10;mode++) {
            ONAlphaDrawingView *probe=[[ONAlphaDrawingView alloc] initWithFrame:CGRectMake(0,0,36,36)];
            BOOL initial=probe.opaque,initialLayer=probe.layer.opaque;
            switch(mode) {
                case 1:probe.opaque=YES;break;case 2:probe.opaque=NO;break;
                case 3:probe.backgroundColor=UIColor.clearColor;break;
                case 4:probe.backgroundColor=nil;break;
                case 5:probe.backgroundColor=UIColor.clearColor;probe.opaque=YES;break;
                case 6:probe.opaque=YES;probe.backgroundColor=UIColor.clearColor;break;
                case 7:probe.backgroundColor=UIColor.clearColor;probe.backgroundColor=nil;break;
                case 8:probe.backgroundColor=UIColor.clearColor;probe.backgroundColor=UIColor.whiteColor;break;
                case 9:probe.backgroundColor=[UIColor colorWithWhite:0 alpha:0.5];break;
            }
            [probe setNeedsDisplay];[probe.layer displayIfNeeded];memset(canvas,0,sizeof canvas);
            CGContextRef context=CGBitmapContextCreate(canvas,36,36,8,144,color,kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast);
            CGContextSetRGBFillColor(context,1,1,1,1);CGContextFillRect(context,CGRectMake(0,0,36,36));
            CGContextTranslateCTM(context,0,36);CGContextScaleCTM(context,1,-1);
            [probe.layer renderInContext:context];CGContextRelease(context);
            uint8_t *p=canvas+(18*36+6)*4,*q=canvas+(18*36+30)*4;
            states[mode]=(probe.opaque ? 1 : 0) | (probe.layer.opaque ? 2 : 0);
            for(int j=0;j<3;j++)memcpy(output+24+mode*12+j*4,canvas+(18*36+(6+j*12))*4,4);
            fprintf(stderr,"[CI-NATIVE-OPACITY] mode=%d initial=%d initialLayer=%d view=%d layer=%d transparentPixel=%u,%u,%u,%u halfPixel=%u,%u,%u,%u\n",mode,initial,initialLayer,probe.opaque,probe.layer.opaque,p[0],p[1],p[2],p[3],q[0],q[1],q[2],q[3]);
        }
        CGImageRelease(cg);CGDataProviderRelease(provider);CGColorSpaceRelease(color);return passed;
    }
}
