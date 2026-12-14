// CI-only native accessibility input. Never linked into a delivered IPA.
#import <UIKit/UIKit.h>
#include <stdio.h>
#include <stdlib.h>
#import <AVFoundation/AVFoundation.h>
#import <dlfcn.h>
static BOOL finished=NO;
static NSUInteger attempts=0;
@interface ONNativeOpacityProbe : UIView
@end
@implementation ONNativeOpacityProbe
- (void)drawRect:(CGRect)rect {
    [[UIColor redColor] setFill];UIRectFill(CGRectMake(12,0,12,36));
    [[UIColor colorWithRed:0 green:0 blue:1 alpha:128.0/255] setFill];
    UIRectFillUsingBlendMode(CGRectMake(24,0,12,36),kCGBlendModeNormal);
}
@end
// Independent UIKit defaults, no guest object or visible test window.
static void describe_opacity_defaults(void) {
    @autoreleasepool {
        for (int mode=0;mode<7;mode++) {
            ONNativeOpacityProbe *view=[[ONNativeOpacityProbe alloc] initWithFrame:CGRectMake(0,0,36,36)];
            BOOL initial=view.opaque,initialLayer=view.layer.opaque;
            switch(mode) {
                case 1:view.opaque=YES;break;
                case 2:view.opaque=NO;break;
                case 3:view.backgroundColor=UIColor.clearColor;break;
                case 4:view.backgroundColor=nil;break;
                case 5:view.backgroundColor=UIColor.clearColor;view.opaque=YES;break;
                case 6:view.opaque=YES;view.backgroundColor=UIColor.clearColor;break;
            }
            [view setNeedsDisplay];[view.layer displayIfNeeded];
            uint8_t canvas[36*36*4]={0};
            CGColorSpaceRef space=CGColorSpaceCreateDeviceRGB();
            CGContextRef context=CGBitmapContextCreate(canvas,36,36,8,144,space,kCGBitmapByteOrder32Big|kCGImageAlphaPremultipliedLast);
            CGContextSetRGBFillColor(context,1,1,1,1);CGContextFillRect(context,CGRectMake(0,0,36,36));
            CGContextTranslateCTM(context,0,36);CGContextScaleCTM(context,1,-1);
            [view.layer renderInContext:context];CGContextRelease(context);CGColorSpaceRelease(space);
            uint8_t *p=canvas+(18*36+6)*4,*q=canvas+(18*36+30)*4;
            fprintf(stderr,"[CI-NATIVE-OPACITY] mode=%d initial=%d initialLayer=%d view=%d layer=%d transparentPixel=%u,%u,%u,%u halfPixel=%u,%u,%u,%u\n",mode,initial,initialLayer,view.opaque,view.layer.opaque,p[0],p[1],p[2],p[3],q[0],q[1],q[2],q[3]);
        }
    }
}
static NSString *normalize(NSString *text) {
    return [[(text ?: @"") stringByReplacingOccurrencesOfString:@"’" withString:@"'"] lowercaseString];
}
static BOOL activate(id element,NSString *choice,NSMutableSet *visited,NSUInteger depth) {
    if (!element || depth>24 || visited.count>1024) return NO;
    NSValue *key=[NSValue valueWithPointer:(__bridge const void *)element];
    if ([visited containsObject:key]) return NO;
    [visited addObject:key];
    NSString *label=[element respondsToSelector:@selector(accessibilityLabel)]?[element accessibilityLabel]:nil;
    if ([element isKindOfClass:UILabel.class] && !label.length) label=[(UILabel *)element text];
    if (attempts<=4 && visited.count<96) fprintf(stderr,"[CI-NATIVE-ALERT-TREE] class=%s label=%s control=%d\n",NSStringFromClass([element class]).UTF8String,(label?:@"").UTF8String,[element isKindOfClass:UIControl.class]);
    if ([element isKindOfClass:UIButton.class]) {
        NSString *title=[(UIButton *)element titleForState:UIControlStateNormal];
        if (title.length) label=title;
    }
    if ([normalize(label) isEqualToString:choice]) {
        fprintf(stderr,"[CI-NATIVE-ALERT] matched class=%s label=%s\n",NSStringFromClass([element class]).UTF8String,label.UTF8String);
        id candidate=element;
        for (NSUInteger parent=0; candidate && parent<10; parent++) {
            if ([candidate respondsToSelector:@selector(accessibilityActivate)] && [candidate accessibilityActivate]) {
                fprintf(stderr,"[CI-NATIVE-ALERT] public accessibility activation succeeded\n");
                return YES;
            }
            if ([candidate isKindOfClass:UIControl.class]) {
                [(UIControl *)candidate sendActionsForControlEvents:UIControlEventTouchUpInside];
                fprintf(stderr,"[CI-NATIVE-ALERT] public control action delivered\n");
                return YES;
            }
            candidate=[candidate isKindOfClass:UIView.class]?[(UIView *)candidate superview]:nil;
        }
    }
    if ([element isKindOfClass:UIView.class]) {
        for (UIView *child in [(UIView *)element subviews]) if (activate(child,choice,visited,depth+1)) return YES;
    }
    if ([element respondsToSelector:@selector(accessibilityElements)]) {
        for (id child in [element accessibilityElements]) if (activate(child,choice,visited,depth+1)) return YES;
    }
    return NO;
}
static void tick(void) {
    if (finished || ++attempts>120) return;
    NSString *choice=normalize([NSString stringWithUTF8String:getenv("OLDNEWIOS_NATIVE_ALERT_CHOICE")?:""]);
    if (!choice.length) return;
    NSMutableSet *visited=[NSMutableSet new];
    NSMutableOrderedSet<UIWindow *> *windows=[NSMutableOrderedSet orderedSetWithArray:UIApplication.sharedApplication.windows];
    for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
        if ([scene isKindOfClass:UIWindowScene.class]) [windows addObjectsFromArray:((UIWindowScene *)scene).windows];
    }
    if (attempts==1 || attempts==4) fprintf(stderr,"[CI-NATIVE-ALERT] native driver active windows=%lu choice=%s\n",(unsigned long)windows.count,choice.UTF8String);
    for (UIWindow *window in windows) {
        // Dismiss UIKit's first-use keyboard tutorial before guest input.
        // This is a native accessibility action, not a guest state bypass.
        activate(window,@"continue",[NSMutableSet new],0);
        if (activate(window,choice,visited,0)) {finished=YES;break;}
    }
    if (!finished) dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC),dispatch_get_main_queue(),^{tick();});
}
static void describe_audio_route(void) {
    @autoreleasepool {
        AVAudioSession *session=AVAudioSession.sharedInstance;
        NSMutableArray *types=[NSMutableArray new];
        for (AVAudioSessionPortDescription *port in session.currentRoute.outputs) [types addObject:port.portType];
        fprintf(stderr,"[CI-NATIVE-AUDIO-ROUTE] outputs=%s rate=%.1f channels=%lu\n",types.description.UTF8String,session.sampleRate,(unsigned long)session.outputNumberOfChannels);
        const char *names[]={"kAudioSession_AudioRouteKey_Inputs","kAudioSession_AudioRouteKey_Outputs","kAudioSession_AudioRouteKey_Type","kAudioSessionOutputRoute_Headphones"};
        for (NSUInteger i=0;i<4;i++) {
            CFStringRef *address=(CFStringRef *)dlsym(RTLD_DEFAULT,names[i]);
            char value[256]={0};
            if (address && *address && CFGetTypeID(*address)==CFStringGetTypeID()) CFStringGetCString(*address,value,sizeof(value),kCFStringEncodingUTF8);
            fprintf(stderr,"[CI-NATIVE-AUDIO-CONSTANT] name=%s found=%d value=%s\n",names[i],address!=NULL,value);
        }
    }
}
__attribute__((constructor)) static void initialize_probe(void) {
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC),dispatch_get_main_queue(),^{describe_opacity_defaults();});
    if (getenv("OLDNEWIOS_AUDIO_ROUTE_TRACE")) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC),dispatch_get_main_queue(),^{describe_audio_route();});
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,30*NSEC_PER_SEC),dispatch_get_main_queue(),^{describe_audio_route();});
    }
    if (!getenv("OLDNEWIOS_NATIVE_ALERT_CHOICE")) return;
    const char *delay = getenv("OLDNEWIOS_NATIVE_ALERT_DELAY");
    NSInteger seconds = delay ? MAX(2, MIN(180, atoi(delay))) : 2;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,seconds*NSEC_PER_SEC),dispatch_get_main_queue(),^{tick();});
}
