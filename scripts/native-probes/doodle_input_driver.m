// CI-only input replay. Never linked into device IPAs or used as sensor proof.
#include "native_alert_driver.m"
#import <CoreMotion/CoreMotion.h>
#import <objc/runtime.h>

static double input_start;
@interface ONCISensorReading : NSObject
@end
@implementation ONCISensorReading
- (CMAcceleration)acceleration {
    double t=NSProcessInfo.processInfo.systemUptime-input_start;
    return (CMAcceleration){(t>=76 && t<85)?0.85:0.0,0.0,-1.0};
}
- (NSTimeInterval)timestamp { return NSProcessInfo.processInfo.systemUptime; }
@end
static BOOL ci_available(id self,SEL cmd) { return YES; }
static id ci_acceleration(id self,SEL cmd) {
    static ONCISensorReading *reading;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ reading=[ONCISensorReading new]; });
    return reading;
}
static UITextField *ci_find_editor(UIView *view) {
    if ([view isKindOfClass:UITextField.class] && view.isFirstResponder) return (UITextField *)view;
    for (UIView *child in view.subviews) {
        UITextField *field=ci_find_editor(child);
        if (field) return field;
    }
    return nil;
}
static BOOL typed_name;
static void ci_type_name(void) {
    double t=NSProcessInfo.processInfo.systemUptime-input_start;
    if (t>175 || typed_name) return;
    for (UIWindow *window in UIApplication.sharedApplication.windows) {
        activate(window,@"continue",[NSMutableSet new],0);
        UITextField *field=ci_find_editor(window);
        if (!field) continue;
        [field setMarkedText:@"play" selectedRange:NSMakeRange(4,0)];
        [NSNotificationCenter.defaultCenter postNotificationName:UITextFieldTextDidChangeNotification object:field];
        [field setMarkedText:@"Player玩家" selectedRange:NSMakeRange(8,0)];
        [field unmarkText];
        [NSNotificationCenter.defaultCenter postNotificationName:UITextFieldTextDidChangeNotification object:field];
        fprintf(stderr,"[CI-GAMEOVER-IME] native composition committed at t=%.2f chars=%lu\n",t,(unsigned long)field.text.length);
        typed_name=YES;
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC),dispatch_get_main_queue(),^{ci_type_name();});
}
__attribute__((constructor)) static void ci_gameover_input(void) {
    if (!getenv("OLDNEWIOS_CI_GAMEOVER_INPUT")) return;
    input_start=NSProcessInfo.processInfo.systemUptime;
    Class manager=CMMotionManager.class;
    for (NSString *name in @[@"isAccelerometerAvailable",@"isAccelerometerActive"]) {
        Method method=class_getInstanceMethod(manager,NSSelectorFromString(name));
        if (method) method_setImplementation(method,(IMP)ci_available);
    }
    Method data=class_getInstanceMethod(manager,@selector(accelerometerData));
    if (data) method_setImplementation(data,(IMP)ci_acceleration);
    fprintf(stderr,"[CI-GAMEOVER-MOTION] test-only CoreMotion input replay: neutral, tilt76-85s, neutral; not a hardware sensor validation\n");
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,100*NSEC_PER_SEC),dispatch_get_main_queue(),^{ci_type_name();});
}
