/*
 * iOS 27 Simulator host for the exact shared production EAGL adapter.
 * No QEMU instance, guest graphics state, Apple firmware, or guest app runs.
 */
#import <UIKit/UIKit.h>
#import <Foundation/Foundation.h>
#include <OpenGLES/ES3/gl.h>
#include <stdio.h>
#include <unistd.h>
#include "eagl-platform.h"

@interface EAGLHostAppDelegate : UIResponder <UIApplicationDelegate>
@property(nonatomic, strong) UIWindow *window;
@end

@implementation EAGLHostAppDelegate
- (BOOL)application:(UIApplication *)application
        didFinishLaunchingWithOptions:(NSDictionary *)options
{
    (void)application;
    (void)options;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        @autoreleasepool {
            NSString *directory = [NSHomeDirectory() stringByAppendingPathComponent:@"Documents"];
            [[NSFileManager defaultManager] createDirectoryAtPath:directory
                                      withIntermediateDirectories:YES
                                                       attributes:nil error:nil];
            NSString *logPath = [directory stringByAppendingPathComponent:@"eagl-host-selftest.log"];
            FILE *stream = freopen(logPath.fileSystemRepresentation, "w", stderr);
            if (!stream) {
                NSString *failure = @"[EAGL-HOST] result=fail reason=cannot-open-log\n";
                [failure writeToFile:logPath atomically:YES encoding:NSUTF8StringEncoding error:nil];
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
        }
    });
    return YES;
}
@end

int main(int argc, char *argv[])
{
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(EAGLHostAppDelegate.class));
    }
}
