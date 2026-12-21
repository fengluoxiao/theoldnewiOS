/*
 * iOS 27 Simulator integration harness for the production frame path.
 *
 * The guest is the authored LCD ROM bundled with this test app. QEMU, its
 * LCD model, frame-copy ABI, CoreGraphics image, and visible layer are all
 * real. This file contains no guest emulator, fake surface, firmware, or
 * product UI.
 */
#import <UIKit/UIKit.h>
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <QuartzCore/QuartzCore.h>

#include <errno.h>
#include <pthread.h>
#include <stdlib.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>

extern char **environ;

#include "qemu-ios-ui.h"
#include "FramePool.h"

extern bool onios_frame_changed(uint64_t serial);
extern bool onios_copy_frame(void *destination, size_t capacity,
                             int *width, int *height, uint64_t *serial);
extern void qemu_ios_ui_quit(void);

@interface FrameHostSceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@property(nonatomic, strong) UIView *guestView;
@property(nonatomic, strong) CADisplayLink *displayLink;
@property(nonatomic, copy) NSString *documents;
@property(nonatomic, copy) NSString *norPath;
@property(nonatomic, copy) NSString *nandPath;
@property(nonatomic, strong) NSMutableString *semihost;
@property(nonatomic) FirmwareFramePool framePool;
@property(nonatomic) int hostFD;
@property(nonatomic) int qemuFD;
@property(nonatomic) int engineStatus;
@property(nonatomic) BOOL engineThreadStarted;
@property(nonatomic) BOOL engineReturned;
@property(nonatomic) BOOL failed;
@property(nonatomic) BOOL completed;
@property(nonatomic) BOOL stagePresented;
@property(nonatomic) BOOL sawEnd;
@property(nonatomic) BOOL stageAwaiting;
@property(nonatomic) BOOL stageCommitted;
@property(nonatomic) NSUInteger stageTicks;
@property(nonatomic) char stage;
@property(nonatomic) uint64_t frameSerial;
@property(nonatomic) uint64_t stageSerial;
@property(nonatomic) pthread_t engineThread;
@end

@interface FrameHostAppDelegate : UIResponder <UIApplicationDelegate>
@end

static NSString *FHPath(FrameHostSceneDelegate *host, NSString *name)
{
    return [host.documents stringByAppendingPathComponent:name];
}

static BOOL FHWriteJSON(FrameHostSceneDelegate *host, NSDictionary *value,
                        NSString *name)
{
    NSError *error = nil;
    NSData *data = [NSJSONSerialization dataWithJSONObject:value
                                                    options:NSJSONWritingPrettyPrinted
                                                      error:&error];
    if (!data) return NO;
    return [data writeToFile:FHPath(host, name)
                     options:NSDataWritingAtomic
                       error:&error];
}

static void FHLog(FrameHostSceneDelegate *host, NSString *line)
{
    NSString *path = FHPath(host, @"frame-host.log");
    NSString *record = [line stringByAppendingString:@"\n"];
    NSFileHandle *handle = [NSFileHandle fileHandleForWritingAtPath:path];
    if (!handle) {
        [record writeToFile:path atomically:YES encoding:NSUTF8StringEncoding error:nil];
        return;
    }
    [handle seekToEndOfFile];
    [handle writeData:[record dataUsingEncoding:NSUTF8StringEncoding]];
    [handle closeFile];
}

static BOOL FHState(FrameHostSceneDelegate *host, NSString *phase,
                    NSString *result, char stage, uint64_t serial,
                    int width, int height, uint64_t matches, BOOL image,
                    NSString *reason)
{
    const char *lcdReady = getenv("IT_LCD_READY");
    const char *tvoutReady = getenv("IT_TVOUT_READY");
    NSString *lcdValue = lcdReady ? [NSString stringWithUTF8String:lcdReady] : @"";
    NSString *tvoutValue = tvoutReady ? [NSString stringWithUTF8String:tvoutReady] : @"";
    NSMutableDictionary *state = [@{
        @"phase": phase ?: @"failed",
        @"result": result ?: @"fail",
        @"stage": stage ? [NSString stringWithFormat:@"%c", stage] : @"",
        @"serial": @(serial),
        @"width": @(width),
        @"height": @(height),
        @"pixelMatches": @(matches),
        @"expectedPixels": @(320u * 480u),
        @"CGImage": @(image),
        @"semihost": host.semihost ?: @"",
        @"engineExited": @(host.engineReturned),
        @"engineExit": @(host.engineStatus),
        @"requestedAccel": @"tcg,thread=multi",
        @"runtimeEnvironment": @{@"IT_LCD_READY": lcdValue,
                                 @"IT_TVOUT_READY": tvoutValue}
    } mutableCopy];
    if (reason.length) state[@"reason"] = reason;
    return FHWriteJSON(host, state, @"frame-host-state.json");
}

static void FHFail(FrameHostSceneDelegate *host, NSString *reason)
{
    @synchronized (host) {
        if (host.failed || host.completed) return;
        host.failed = YES;
        host.stageAwaiting = NO;
        FHLog(host, [NSString stringWithFormat:@"failed: %@", reason]);
        FHState(host, @"failed", @"fail", host.stage, host.stageSerial,
                0, 0, 0, NO, reason);
    }
    if (qemu_ios_ui_ready()) qemu_ios_ui_quit();
}

static BOOL FHMatchPixels(const uint8_t *pixels, int width, int height,
                          char stage, uint64_t *matches)
{
    if (!pixels || width != 320 || height != 480) return NO;
    uint8_t blue = 0, green = 0, red = 0;
    if (stage == 'A') green = 255;
    else if (stage == 'B') blue = 255;
    else if (stage == 'C') red = 255;
    else return NO;

    uint64_t count = 0;
    for (int y = 0; y < height; y++) {
        const uint8_t *row = pixels + (size_t)y * width * 4;
        for (int x = 0; x < width; x++) {
            const uint8_t *pixel = row + x * 4;
            if (pixel[0] == blue && pixel[1] == green && pixel[2] == red) count++;
        }
    }
    if (matches) *matches = count;
    return count == (uint64_t)width * height;
}

static void *FHEngineThread(void *opaque)
{
    @autoreleasepool {
        FrameHostSceneDelegate *host = (__bridge FrameHostSceneDelegate *)opaque;
        NSString *rom = [host.documents stringByAppendingPathComponent:@"display.rom"];
        NSArray<NSString *> *arguments = @[
            @"FrameBridgeHost", @"-M",
            [NSString stringWithFormat:
                @"iPod-Touch,bootrom=%@,nor=%@,nand=%@,amc-mode=handshake",
                rom, host.norPath, host.nandPath],
        @"-accel", @"tcg,thread=multi",
            @"-display", @"none", @"-monitor", @"none", @"-serial", @"none",
            @"-nic", @"none", @"-audio", @"driver=none",
            @"-semihosting-config", @"enable=on,target=native,chardev=sh",
            @"-chardev", [NSString stringWithFormat:
                @"socket,id=sh,fd=%d,server=off", host.qemuFD]
        ];
        FHLog(host, [@"engine args:\n" stringByAppendingString:
                     [arguments componentsJoinedByString:@"\n"]]);
        char **argv = calloc(arguments.count + 1, sizeof(char *));
        if (!argv) {
            FHFail(host, @"cannot allocate engine arguments");
            @synchronized (host) { host.engineStatus = -1; host.engineReturned = YES; }
            return NULL;
        }
        BOOL argumentsReady = YES;
        for (NSUInteger index = 0; index < arguments.count; index++) {
            argv[index] = strdup(arguments[index].UTF8String);
            if (!argv[index]) argumentsReady = NO;
        }
        int status = -1;
        if (argumentsReady) status = qemu_ios_main((int)arguments.count, argv);
        else FHFail(host, @"cannot copy engine arguments");
        for (NSUInteger index = 0; index < arguments.count; index++) free(argv[index]);
        free(argv);
        @synchronized (host) {
            host.engineStatus = status;
            host.engineReturned = YES;
        }
        return NULL;
    }
}

static BOOL FHWaitForAck(FrameHostSceneDelegate *host, char expected)
{
    NSString *path = FHPath(host, @"frame-host-ack.txt");
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:120.0];
    while ([deadline timeIntervalSinceNow] > 0) {
        NSData *data = [NSData dataWithContentsOfFile:path];
        @synchronized (host) {
            if (host.failed) return NO;
            if (data.length == 1 && ((const char *)data.bytes)[0] == expected &&
                host.stagePresented) {
                [[NSFileManager defaultManager] removeItemAtPath:path error:nil];
                return YES;
            }
        }
        [NSThread sleepForTimeInterval:0.1];
    }
    return NO;
}

static BOOL FHWaitForEngine(FrameHostSceneDelegate *host)
{
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:30.0];
    while ([deadline timeIntervalSinceNow] > 0) {
        BOOL returned = NO;
        @synchronized (host) {
            returned = host.engineReturned;
        }
        if (returned) {
            int joinResult = pthread_join(host.engineThread, NULL);
            if (joinResult != 0) {
                FHFail(host, [NSString stringWithFormat:@"pthread_join failed: %d", joinResult]);
                return NO;
            }
            return YES;
        }
        [NSThread sleepForTimeInterval:0.1];
    }
    FHFail(host, @"engine did not exit after qemu_ios_ui_quit");
    pthread_detach(host.engineThread);
    return NO;
}

static void FHSemihostWorker(FrameHostSceneDelegate *host)
{
    struct timeval timeout = { .tv_sec = 120, .tv_usec = 0 };
    setsockopt(host.hostFD, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
    char expectedStages[] = { 'A', 'B', 'C' };
    for (unsigned index = 0; index < 3; index++) {
        char marker = 0;
        if (recv(host.hostFD, &marker, 1, MSG_WAITALL) != 1 ||
            marker != expectedStages[index]) {
            FHFail(host, @"unexpected semihost stage marker");
            return;
        }
        @synchronized (host) {
            [host.semihost appendFormat:@"%c", marker];
            host.stage = marker;
            host.stageSerial = 0;
            host.frameSerial = 0;
            host.stageAwaiting = YES;
            host.stageCommitted = NO;
            host.stagePresented = NO;
            host.stageTicks = 0;
        }
        if (!FHWaitForAck(host, (char)(marker + ('a' - 'A')))) {
            FHFail(host, @"external screenshot acknowledgement timed out");
            return;
        }
        char ack = (char)(marker + ('a' - 'A'));
        if (send(host.hostFD, &ack, 1, 0) != 1) {
            FHFail(host, @"semihost acknowledgement write failed");
            return;
        }
    }

    char end = 0;
    if (recv(host.hostFD, &end, 1, MSG_WAITALL) != 1 || end != 'E') {
        FHFail(host, @"missing semihost E marker");
        return;
    }
    @synchronized (host) {
        [host.semihost appendString:@"E"];
        host.sawEnd = YES;
    }
    if (qemu_ios_ui_ready()) qemu_ios_ui_quit();
    if (host.engineThreadStarted) FHWaitForEngine(host);

    BOOL completed = NO;
    BOOL completionStateFailed = NO;
    BOOL engineFailed = NO;
    @synchronized (host) {
        if (!host.failed && host.engineReturned && host.engineStatus == 0) {
            completionStateFailed = !FHState(host, @"completed", @"pass", 0,
                                             host.stageSerial, 320, 480,
                                             320u * 480u, YES, nil);
            if (!completionStateFailed) {
                host.completed = YES;
                completed = YES;
            }
        } else if (!host.failed) {
            engineFailed = YES;
        }
    }
    if (completionStateFailed) FHFail(host, @"cannot write completed state");
    else if (engineFailed) FHFail(host, @"engine returned nonzero after E");
    else if (completed) FHLog(host, @"completed: semihost=ABCE engineExited=true engineExit=0");
}

@implementation FrameHostSceneDelegate

- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session
       options:(UISceneConnectionOptions *)connectionOptions
{
    (void)session;
    (void)connectionOptions;
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.documents = [NSHomeDirectory() stringByAppendingPathComponent:@"Documents"];
    [[NSFileManager defaultManager] createDirectoryAtPath:self.documents
                              withIntermediateDirectories:YES attributes:nil error:nil];
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.guestView = [UIView new];
    self.guestView.backgroundColor = UIColor.blackColor;
    self.guestView.layer.contentsGravity = kCAGravityResizeAspect;
    self.window.rootViewController = [UIViewController new];
    self.window.rootViewController.view = self.guestView;
    [self.window makeKeyAndVisible];
    self.hostFD = -1;
    self.qemuFD = -1;
    self.engineStatus = -999;
    self.semihost = [NSMutableString string];
}

- (void)sceneDidBecomeActive:(UIScene *)scene
{
    (void)scene;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ [self startProbe]; });
}

- (void)startProbe
{
    NSString *bundleROM = [[NSBundle mainBundle] pathForResource:@"display" ofType:@"rom"];
    if (!bundleROM) { FHFail(self, @"display.rom missing from app bundle"); return; }
    NSString *tmp = [NSTemporaryDirectory() stringByAppendingPathComponent:
                     [@"frame-host-" stringByAppendingString:NSUUID.UUID.UUIDString]];
    [[NSFileManager defaultManager] createDirectoryAtPath:tmp
                              withIntermediateDirectories:YES attributes:nil error:nil];
    self.norPath = [tmp stringByAppendingPathComponent:@"nor.bin"];
    self.nandPath = [tmp stringByAppendingPathComponent:@"nand"];
    NSString *romPath = [self.documents stringByAppendingPathComponent:@"display.rom"];
    [[NSFileManager defaultManager] removeItemAtPath:romPath error:nil];
    if (![[NSFileManager defaultManager] copyItemAtPath:bundleROM toPath:romPath error:nil]) {
        FHFail(self, @"cannot copy display.rom into Documents"); return;
    }
    NSMutableData *zero = [NSMutableData dataWithLength:1024u * 1024u];
    if (![zero writeToFile:self.norPath atomically:YES]) {
        FHFail(self, @"cannot create NOR fixture"); return;
    }
    if (![[NSFileManager defaultManager] createDirectoryAtPath:self.nandPath
                                  withIntermediateDirectories:YES attributes:nil error:nil]) {
        FHFail(self, @"cannot create empty NAND fixture"); return;
    }
    NSString *logPath = FHPath(self, @"frame-host.log");
    FILE *stderrFile = freopen(logPath.fileSystemRepresentation, "a", stderr);
    FILE *stdoutFile = freopen(logPath.fileSystemRepresentation, "a", stdout);
    if (!stderrFile || !stdoutFile) { FHFail(self, @"cannot redirect engine log"); return; }
    setvbuf(stderr, NULL, _IOLBF, 0);
    setvbuf(stdout, NULL, _IOLBF, 0);

    NSMutableArray<NSString *> *inheritedFlags = [NSMutableArray array];
    for (char **entry = environ; entry && *entry; entry++) {
        const char *equals = strchr(*entry, '=');
        size_t length = equals ? (size_t)(equals - *entry) : strlen(*entry);
        if ((length >= 3 && !strncmp(*entry, "IT_", 3)) ||
            (length >= 3 && !strncmp(*entry, "LT_", 3))) {
            NSString *name = [[NSString alloc] initWithBytes:*entry length:length
                                                     encoding:NSUTF8StringEncoding];
            if (name) [inheritedFlags addObject:name];
        }
    }
    for (NSString *name in inheritedFlags) {
        if (unsetenv(name.UTF8String) != 0) {
            FHFail(self, [NSString stringWithFormat:@"cannot clear inherited runtime flag %@", name]);
            return;
        }
    }
    if (setenv("IT_LCD_READY", "1", 1) != 0 ||
        setenv("IT_TVOUT_READY", "1", 1) != 0) {
        FHFail(self, @"cannot set LCD/TV-out readiness flags");
        return;
    }

    int sockets[2] = {-1, -1};
    if (socketpair(AF_UNIX, SOCK_STREAM, 0, sockets) != 0) {
        FHFail(self, @"socketpair failed"); return;
    }
    self.hostFD = sockets[0];
    self.qemuFD = sockets[1];
#ifdef SO_NOSIGPIPE
    int noSIGPIPE = 1;
    setsockopt(self.hostFD, SOL_SOCKET, SO_NOSIGPIPE, &noSIGPIPE, sizeof(noSIGPIPE));
    setsockopt(self.qemuFD, SOL_SOCKET, SO_NOSIGPIPE, &noSIGPIPE, sizeof(noSIGPIPE));
#endif
    [[NSFileManager defaultManager] removeItemAtPath:FHPath(self, @"frame-host-ack.txt") error:nil];
    FHLog(self, @"running: qemu_ios_main runtimeEnvironment IT_LCD_READY=1 IT_TVOUT_READY=1");
    if (!FHState(self, @"running", @"pending", 0, 0, 0, 0, 0, NO, nil)) {
        close(self.hostFD); close(self.qemuFD);
        self.hostFD = self.qemuFD = -1;
        FHFail(self, @"cannot write running state"); return;
    }
    self.displayLink = [CADisplayLink displayLinkWithTarget:self selector:@selector(frameTick:)];
    [self.displayLink addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
    pthread_attr_t attributes;
    int attrResult = pthread_attr_init(&attributes);
    if (attrResult != 0) {
        close(self.hostFD); close(self.qemuFD);
        self.hostFD = self.qemuFD = -1;
        FHFail(self, @"pthread_attr_init failed"); return;
    }
    attrResult = pthread_attr_setstacksize(&attributes, 8u * 1024u * 1024u);
    if (attrResult != 0) {
        pthread_attr_destroy(&attributes);
        close(self.hostFD); close(self.qemuFD);
        self.hostFD = self.qemuFD = -1;
        FHFail(self, @"cannot set 8 MiB engine stack"); return;
    }
    int createResult = pthread_create(&_engineThread, &attributes,
                                      FHEngineThread, (__bridge void *)self);
    pthread_attr_destroy(&attributes);
    if (createResult != 0) {
        close(self.hostFD); close(self.qemuFD); self.hostFD = self.qemuFD = -1;
        FHFail(self, [NSString stringWithFormat:@"pthread_create failed: %d", createResult]);
        return;
    }
    self.engineThreadStarted = YES;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        @autoreleasepool {
            @try { FHSemihostWorker(self); }
            @finally {
                if (self.hostFD >= 0) close(self.hostFD);
                self.hostFD = -1;
            }
        }
    });
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 480 * NSEC_PER_SEC),
                   dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            @synchronized (self) {
                if (self.completed || self.failed) return;
            }
            FHFail(self, @"total frame probe deadline expired");
        }
    });
}

- (void)frameTick:(CADisplayLink *)link
{
    (void)link;
    BOOL stateWriteFailed = NO;
    @synchronized (self) {
        if (self.stageCommitted && self.stageAwaiting) {
            self.stageTicks++;
            if (self.stageTicks >= 2) {
                self.stageAwaiting = NO;
                self.stagePresented = YES;
                if (!FHState(self, @"presented", @"pending", self.stage,
                             self.stageSerial, 320, 480, 320u * 480u, YES, nil)) {
                    stateWriteFailed = YES;
                }
            }
        }
        if (!self.stageAwaiting || self.stageCommitted || self.failed ||
            !qemu_ios_ui_ready()) {
            /* A committed frame is ticked above even when no new QEMU frame exists. */
        } else {
            uint64_t serial = self.frameSerial;
            int width = 0, height = 0;
            FirmwareFrameSlot *slot = FirmwareFrameAcquire(&_framePool, 320u * 480u * 4);
            if (slot && onios_frame_changed(serial) &&
                onios_copy_frame(slot->bytes, slot->capacity, &width, &height, &serial)) {
                uint64_t matches = 0;
                if (FHMatchPixels(slot->bytes, width, height, self.stage, &matches)) {
                    CGColorSpaceRef colors = CGColorSpaceCreateDeviceRGB();
                    CGDataProviderRef provider = CGDataProviderCreateWithData(
                        slot, slot->bytes, (size_t)width * height * 4,
                        FirmwareFrameProviderRelease);
                    CGImageRef image = provider ? CGImageCreate(width, height, 8, 32,
                        width * 4, colors, kCGBitmapByteOrder32Little |
                        kCGImageAlphaNoneSkipFirst, provider, NULL, NO,
                        kCGRenderingIntentDefault) : NULL;
                    if (image) {
                        [CATransaction begin];
                        [CATransaction setDisableActions:YES];
                        self.guestView.layer.contents = (__bridge id)image;
                        [CATransaction commit];
                        CGImageRelease(image);
                        CGDataProviderRelease(provider);
                        CGColorSpaceRelease(colors);
                        self.frameSerial = serial;
                        self.stageSerial = serial;
                        self.stageCommitted = YES;
                        self.stageTicks = 0;
                        if (!FHState(self, @"committed", @"pending", self.stage,
                                     serial, width, height, matches, YES, nil)) {
                            stateWriteFailed = YES;
                        }
                    } else {
                        if (provider) CGDataProviderRelease(provider);
                        else FirmwareFrameRelease(slot);
                        CGColorSpaceRelease(colors);
                    }
                } else {
                    FirmwareFrameRelease(slot);
                }
            } else if (slot) {
                FirmwareFrameRelease(slot);
            }
        }
    }
    if (stateWriteFailed) FHFail(self, @"cannot write frame-host-state.json");
}
@end

@implementation FrameHostAppDelegate
- (BOOL)application:(UIApplication *)application
    didFinishLaunchingWithOptions:(NSDictionary *)options
{
    (void)application; (void)options; return YES;
}
- (UISceneConfiguration *)application:(UIApplication *)application
    configurationForConnectingSceneSession:(UISceneSession *)session
    options:(UISceneConnectionOptions *)options
{
    (void)application; (void)options;
    UISceneConfiguration *configuration = [[UISceneConfiguration alloc]
        initWithName:@"FrameHost" sessionRole:session.role];
    configuration.delegateClass = FrameHostSceneDelegate.class;
    return configuration;
}
@end

int main(int argc, char *argv[])
{
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil,
                                 NSStringFromClass(FrameHostAppDelegate.class));
    }
}
