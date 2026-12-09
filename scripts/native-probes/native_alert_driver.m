// CI-only native accessibility input. Never linked into a delivered IPA.
#import <UIKit/UIKit.h>
#include <stdio.h>
#include <stdlib.h>
#import <objc/runtime.h>
#import <objc/message.h>
#include <time.h>
#import <os/lock.h>
#import <OpenGLES/ES1/gl.h>
#import <OpenGLES/ES1/glext.h>
static BOOL finished=NO;
static NSUInteger attempts=0;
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
        if (activate(window,choice,visited,0)) {finished=YES;break;}
    }
    if (!finished) dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC),dispatch_get_main_queue(),^{tick();});
}
// CI-only timing around the real Apple EAGL implementation. No drawing,
// scheduling, GL state or guest return values are changed.
static BOOL (*native_present)(id,SEL,NSUInteger);
static os_unfair_lock timing_lock=OS_UNFAIR_LOCK_INIT;
static uint64_t present_calls[4], present_ns[4], previous_frame_ns[4];
static uint64_t monotonic_ns(void) {
    struct timespec time; clock_gettime(CLOCK_MONOTONIC,&time);
    return (uint64_t)time.tv_sec*1000000000ull+(uint64_t)time.tv_nsec;
}
static BOOL timed_present(id context,SEL selector,NSUInteger target) {
    uint64_t start=monotonic_ns();
    BOOL result=native_present(context,selector,target);
    uint64_t now=monotonic_ns();
    uint64_t elapsed=now-start;
    NSUInteger api=((NSUInteger (*)(id,SEL))objc_msgSend)(context,sel_registerName("API"));
    if (api>3) api=0;
    os_unfair_lock_lock(&timing_lock);
    uint64_t count=++present_calls[api]; present_ns[api]+=elapsed;
    if (previous_frame_ns[api]) fprintf(stderr,
        "[CI-NATIVE-FRAME] api=%lu number=%llu t_ns=%llu delta_ms=%.6f present_ms=%.6f\n",
        (unsigned long)api,(unsigned long long)count,(unsigned long long)now,
        (now-previous_frame_ns[api])/1e6,elapsed/1e6);
    previous_frame_ns[api]=now;
    if (count==1) {
        GLint width=0,height=0;
        glGetRenderbufferParameterivOES(GL_RENDERBUFFER_OES,GL_RENDERBUFFER_WIDTH_OES,&width);
        glGetRenderbufferParameterivOES(GL_RENDERBUFFER_OES,GL_RENDERBUFFER_HEIGHT_OES,&height);
        fprintf(stderr,"[CI-NATIVE-PRESENT-SIZE] api=%lu width=%d height=%d highdpi_disabled=%s\n",(unsigned long)api,width,height,getenv("SDL_VIDEO_HIGHDPI_DISABLED")?:"0");
    }
    if (count==1 || count%120==0) fprintf(stderr,
        "[CI-NATIVE-PRESENT-PERF] api=%lu calls=%llu total_ms=%.3f mean_ms=%.3f last_ms=%.3f result=%d\n",
        (unsigned long)api,(unsigned long long)count,present_ns[api]/1e6,
        present_ns[api]/1e6/count,elapsed/1e6,result);
    os_unfair_lock_unlock(&timing_lock);
    return result;
}
static void install_present_timing(void) {
    Class context=NSClassFromString(@"EAGLContext");
    Method method=class_getInstanceMethod(context,sel_registerName("presentRenderbuffer:"));
    if (!method) {fprintf(stderr,"[CI-NATIVE-PRESENT-PERF] native method unavailable\n");return;}
    native_present=(BOOL (*)(id,SEL,NSUInteger))method_setImplementation(method,(IMP)timed_present);
    fprintf(stderr,"[CI-NATIVE-PRESENT-PERF] native EAGL timing installed\n");
}
__attribute__((constructor)) static void initialize_probe(void) {
    if (getenv("OLDNEWIOS_NATIVE_PRESENT_TIMING")) dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC),dispatch_get_main_queue(),^{install_present_timing();});
    if (!getenv("OLDNEWIOS_NATIVE_ALERT_CHOICE")) return;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,2*NSEC_PER_SEC),dispatch_get_main_queue(),^{tick();});
}
