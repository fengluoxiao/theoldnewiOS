/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
// Transport for the host window's actual scene. No guest launch completion,
// replacement UIApplication, view, layout or system-wide FrontBoard service.
#import <UIKit/UIKit.h>
#include <stdint.h>
#include <stddef.h>
#include <math.h>

typedef struct ONFrontBoardSnapshot {
    uint64_t revision;
    double backgroundRemaining;
    float brightness;
    int32_t applicationState, activationState, interfaceOrientation;
    uint32_t connected;
    float x, y, width, height, scale;
} ONFrontBoardSnapshot;
_Static_assert(sizeof(ONFrontBoardSnapshot)==56,"FrontBoard transport size");
_Static_assert(offsetof(ONFrontBoardSnapshot,connected)==32,"FrontBoard transport offsets");

@interface ONFrontBoardSession : NSObject
@property(nonatomic,weak) UIWindow *window;
@property(nonatomic,strong) NSMutableArray *observers;
@property(nonatomic) uint64_t revision;
@end
@implementation ONFrontBoardSession
- (void)dealloc {
    for(id observer in _observers)[NSNotificationCenter.defaultCenter removeObserver:observer];
}
@end

// The caller supplies SDL's exact UIWindow on the main thread. Do not choose
// connectedScenes.firstObject or a key window belonging to another app scene.
uint64_t oldnewios_fb_open(uint64_t windowToken) {
    if(!NSThread.isMainThread||!windowToken)return 0;
    UIWindow *window=(__bridge UIWindow *)(void *)(uintptr_t)windowToken;
    if(![window isKindOfClass:UIWindow.class]||!window.windowScene)return 0;
    ONFrontBoardSession *session=[ONFrontBoardSession new];
    session.window=window;session.revision=1;session.observers=[NSMutableArray new];
    __weak ONFrontBoardSession *weakSession=session;
    for(NSNotificationName name in @[
        UIApplicationDidBecomeActiveNotification,UIApplicationWillResignActiveNotification,
        UIApplicationDidEnterBackgroundNotification,UIApplicationWillEnterForegroundNotification,
        UISceneDidActivateNotification,UISceneWillDeactivateNotification,
        UISceneWillEnterForegroundNotification,UISceneDidEnterBackgroundNotification,
        UISceneDidDisconnectNotification,UIScreenBrightnessDidChangeNotification]) {
        id observer=[NSNotificationCenter.defaultCenter addObserverForName:name object:nil
            queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *notification){
            ONFrontBoardSession *value=weakSession;
            if(!value)return;
            id source=notification.object;
            if([source isKindOfClass:UIScene.class]&&source!=value.window.windowScene)return;
            if([source isKindOfClass:UIScreen.class]&&source!=value.window.screen)return;
            value.revision++;
        }];
        [session.observers addObject:observer];
    }
    return (uint64_t)(uintptr_t)CFBridgingRetain(session);
}

void oldnewios_fb_close(uint64_t token) {
    if(!token)return;
    // Destruction can follow interpreter teardown. Never dispatch_sync from
    // a worker while the main thread is waiting for interpreter completion.
    void *pointer=(void *)(uintptr_t)token;
    if(NSThread.isMainThread){CFRelease(pointer);return;}
    dispatch_async(dispatch_get_main_queue(),^{CFRelease(pointer);});
}

uint8_t oldnewios_fb_snapshot(uint64_t token,ONFrontBoardSnapshot *out) {
    if(!NSThread.isMainThread||!token||!out)return 0;
    ONFrontBoardSession *session=(__bridge ONFrontBoardSession *)(void *)(uintptr_t)token;
    UIWindow *window=session.window;
    UIWindowScene *scene=window.windowScene;
    if(!window||!scene)return 0;
    CGRect bounds=window.bounds;
    *out=(ONFrontBoardSnapshot){session.revision,UIApplication.sharedApplication.backgroundTimeRemaining,
        (float)window.screen.brightness,(int32_t)UIApplication.sharedApplication.applicationState,
        (int32_t)scene.activationState,(int32_t)scene.interfaceOrientation,
        (uint32_t)[UIApplication.sharedApplication.connectedScenes containsObject:scene],
        (float)bounds.origin.x,(float)bounds.origin.y,(float)bounds.size.width,(float)bounds.size.height,
        (float)window.screen.scale};
    return 1;
}

uint8_t oldnewios_fb_set_backlight(uint64_t token,float level) {
    if(!NSThread.isMainThread||!token||!isfinite(level)||level<0||level>1)return 0;
    ONFrontBoardSession *session=(__bridge ONFrontBoardSession *)(void *)(uintptr_t)token;
    UIWindow *window=session.window;
    if(!window||!window.windowScene)return 0;
    window.screen.brightness=(CGFloat)level;
    return 1;
}

uint8_t oldnewios_fb_occluded(const float *rectangles,size_t count) {
    if(!count)return 0;
    if(!rectangles)return 0;
    const float *last=rectangles+(count-1)*4;
    CGRect combined=CGRectMake(last[0],last[1],last[2],last[3]);
    for(size_t index=0;index<count;index++){
        const float *r=rectangles+index*4;
        CGRect result=CGRectUnion(combined,CGRectMake(r[0],r[1],r[2],r[3]));
        // Every original CGRectUnion returns an ARM32 CGFloat record. Keep
        // that rounding boundary between calls, including .9f + .1f edges.
        combined=CGRectMake((float)result.origin.x,(float)result.origin.y,
                            (float)result.size.width,(float)result.size.height);
    }
    return CGRectContainsRect(combined,CGRectMake(0,0,1,1));
}
