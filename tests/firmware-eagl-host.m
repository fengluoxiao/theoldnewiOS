/*
 * iOS 27 Simulator host for the exact shared production EAGL adapter.
 * No QEMU instance, guest graphics state, Apple firmware, or guest app runs.
 */
#import <UIKit/UIKit.h>
#import <Foundation/Foundation.h>
#include <OpenGLES/ES3/gl.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "eagl-platform.h"

/*
 * This small atomic breadcrumb file distinguishes an app that never enters
 * UIApplicationMain from scene startup and from a self-test that blocks after
 * becoming active. It is diagnostic only: a marker never counts as a pass.
 */
static NSString *EAGLLifecyclePath(void)
{
    NSString *documents = [NSHomeDirectory() stringByAppendingPathComponent:@"Documents"];
    NSError *error = nil;
    if (![[NSFileManager defaultManager] createDirectoryAtPath:documents
                                  withIntermediateDirectories:YES
                                                   attributes:nil
                                                        error:&error]) {
        fprintf(stderr, "[EAGL-HOST-LIFECYCLE] documents-create-failed: %s\n",
                error.localizedDescription.UTF8String ?: "unknown");
    }
    return [documents stringByAppendingPathComponent:@"eagl-host-lifecycle.json"];
}

static void EAGLRecordLifecyclePhase(NSString *phase, NSDictionary *details)
{
    static dispatch_queue_t queue;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        queue = dispatch_queue_create("com.fengluoxiao.eagl-host.lifecycle",
                                      DISPATCH_QUEUE_SERIAL);
    });
    dispatch_sync(queue, ^{
        NSString *path = EAGLLifecyclePath();
        NSMutableArray *phases = [NSMutableArray array];
        if (![phase isEqualToString:@"main"]) {
            NSData *previous = [NSData dataWithContentsOfFile:path];
            if (previous) {
                id value = [NSJSONSerialization JSONObjectWithData:previous options:0 error:nil];
                if ([value isKindOfClass:NSDictionary.class] &&
                    [value[@"phases"] isKindOfClass:NSArray.class]) {
                    [phases addObjectsFromArray:value[@"phases"]];
                }
            }
        }
        NSMutableDictionary *entry = [@{
            @"phase": phase,
            @"unixTime": @([[NSDate date] timeIntervalSince1970]),
            @"pid": @(getpid())
        } mutableCopy];
        if (details.count) [entry addEntriesFromDictionary:details];
        [phases addObject:entry];
        NSDictionary *record = @{
            @"schemaVersion": @1,
            @"pid": @(getpid()),
            @"latestPhase": phase,
            @"phases": phases
        };
        NSError *error = nil;
        NSData *data = [NSJSONSerialization dataWithJSONObject:record
                                                       options:NSJSONWritingPrettyPrinted
                                                         error:&error];
        if (data && ![data writeToFile:path options:NSDataWritingAtomic error:&error]) data = nil;
        if (!data) {
            fprintf(stderr, "[EAGL-HOST-LIFECYCLE] phase=%s atomic-write-failed: %s\n",
                    phase.UTF8String ?: "unknown", error.localizedDescription.UTF8String ?: "unknown");
        }
    });
}

static void EAGLRunProductionSelfTest(void)
{
    EAGLRecordLifecyclePhase(@"selftestStart", nil);
    NSString *directory = [NSHomeDirectory() stringByAppendingPathComponent:@"Documents"];
    [[NSFileManager defaultManager] createDirectoryAtPath:directory
                              withIntermediateDirectories:YES
                                               attributes:nil error:nil];
    NSString *logPath = [directory stringByAppendingPathComponent:@"eagl-host-selftest.log"];
    FILE *stream = freopen(logPath.fileSystemRepresentation, "w", stderr);
    if (!stream) {
        int savedErrno = errno;
        NSString *failure = [NSString stringWithFormat:
            @"[EAGL-HOST] result=fail reason=cannot-open-log errno=%d\n", savedErrno];
        [failure writeToFile:logPath atomically:YES encoding:NSUTF8StringEncoding error:nil];
        EAGLRecordLifecyclePhase(@"completed", @{
            @"core": @(-1), @"result": @"fail", @"reason": @"cannot-open-log",
            @"errno": @(savedErrno)
        });
        return;
    }
    (void)freopen(logPath.fileSystemRepresentation, "a", stdout);
    setvbuf(stderr, NULL, _IOLBF, 0);
    setvbuf(stdout, NULL, _IOLBF, 0);
    fprintf(stderr, "[EAGL-HOST] platform=iOS-27-simulator source=production-eagl-context\n");
    fflush(stderr);

    int coreResult = onios_eagl_selftest();
    unsigned surfaceMask = (onios_eagl_surface_ready(1) ? 1u : 0u) |
                           (onios_eagl_surface_ready(2) ? 2u : 0u);
    bool pass = coreResult == 0;
    fprintf(stderr,
            "[EAGL-HOST] result=%s core=%d surface-ready-mask=0x%x "
            "iosurface-success-mask=0x%x fallback-readback-mask=0x%x\n",
            pass ? "pass" : "fail", coreResult, surfaceMask, surfaceMask,
            (~surfaceMask) & 3u);
    fflush(stderr);
    fsync(fileno(stderr));
    EAGLRecordLifecyclePhase(@"completed", @{
        @"core": @(coreResult), @"surfaceReadyMask": @(surfaceMask),
        @"result": pass ? @"pass" : @"fail"
    });
}

@interface EAGLHostSceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@end

@interface EAGLHostAppDelegate : UIResponder <UIApplicationDelegate>
@end

@implementation EAGLHostAppDelegate
- (BOOL)application:(UIApplication *)application
        didFinishLaunchingWithOptions:(NSDictionary *)options
{
    (void)application;
    (void)options;
    EAGLRecordLifecyclePhase(@"didFinish", nil);
    return YES;
}

- (UISceneConfiguration *)application:(UIApplication *)application
              configurationForConnectingSceneSession:(UISceneSession *)session
                                               options:(UISceneConnectionOptions *)options
{
    (void)application;
    (void)options;
    UISceneConfiguration *configuration = [[UISceneConfiguration alloc]
        initWithName:@"EAGLHost" sessionRole:session.role];
    configuration.delegateClass = EAGLHostSceneDelegate.class;
    return configuration;
}
@end

@implementation EAGLHostSceneDelegate
- (void)scene:(UIScene *)scene
    willConnectToSession:(UISceneSession *)session
                 options:(UISceneConnectionOptions *)connectionOptions
{
    (void)session;
    (void)connectionOptions;
    if (![scene isKindOfClass:UIWindowScene.class]) {
        EAGLRecordLifecyclePhase(@"sceneConnect", @{
            @"result": @"fail", @"reason": @"unexpected-scene-type"
        });
        return;
    }
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    UIViewController *root = [[UIViewController alloc] init];
    root.view.backgroundColor = UIColor.blackColor;
    self.window.rootViewController = root;
    [self.window makeKeyAndVisible];
    EAGLRecordLifecyclePhase(@"sceneConnect", @{
        @"result": @"pass", @"windowCreated": @YES, @"rootViewControllerCreated": @YES
    });
}

- (void)sceneDidBecomeActive:(UIScene *)scene
{
    (void)scene;
    EAGLRecordLifecyclePhase(@"active", nil);
    static dispatch_once_t selfTestOnce;
    dispatch_once(&selfTestOnce, ^{
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
            @autoreleasepool {
                EAGLRunProductionSelfTest();
            }
        });
    });
}
@end

int main(int argc, char *argv[])
{
    @autoreleasepool {
        EAGLRecordLifecyclePhase(@"main", nil);
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(EAGLHostAppDelegate.class));
    }
}
