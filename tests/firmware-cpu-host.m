/* iOS 27 Simulator host for the authored ARM CPU fixture.
 * The fixture runs the real no-JIT TCTI engine and stops at a semihost read
 * barrier after emitting its complete verdict. No Apple firmware is loaded. */
#import <UIKit/UIKit.h>
#import <Foundation/Foundation.h>
#include <pthread.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <unistd.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "qemu-ios-ui.h"
extern void qemu_ios_ui_quit(void);

static NSString *const CPUExpected = @"abcdefghijklmnopqrstuvwxyzzzE";

@interface CPUSceneDelegate : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@property(nonatomic, copy) NSString *documents;
@property(nonatomic, copy) NSString *romPath;
@property(nonatomic, copy) NSString *norPath;
@property(nonatomic, copy) NSString *nandPath;
@property(nonatomic, strong) NSMutableString *stream;
@property(nonatomic) int hostFD;
@property(nonatomic) int qemuFD;
@property(nonatomic) int engineStatus;
@property(nonatomic) BOOL engineReturned;
@property(nonatomic) BOOL engineStarted;
@property(nonatomic) BOOL engineJoined;
@property(nonatomic) BOOL failed;
@property(nonatomic) BOOL completed;
@property(nonatomic) pthread_t engineThread;
@end

@interface CPUAppDelegate : UIResponder <UIApplicationDelegate>
@end

static NSString *CPUPath(CPUSceneDelegate *h, NSString *name) {
    return [h.documents stringByAppendingPathComponent:name];
}

static BOOL CPUWrite(CPUSceneDelegate *h, NSString *phase, NSString *result, NSString *reason) {
    NSMutableDictionary *d = [@{
        @"phase": phase ?: @"failed", @"result": result ?: @"fail",
        @"semihost": h.stream ?: @"", @"expectedSemihost": CPUExpected,
        @"engineExited": @(h.engineReturned), @"engineExit": @(h.engineStatus),
        @"engineJoined": @(h.engineJoined),
        @"engineStarted": @(h.engineStarted),
        @"guestCodeExecuted": (h.stream.length ? @YES : @NO), @"appleFirmwareExecuted": @NO,
        @"requestedAccel": @"tcg,thread=multi"
    } mutableCopy];
    if (reason.length) d[@"reason"] = reason;
    NSError *e = nil;
    NSData *data = [NSJSONSerialization dataWithJSONObject:d options:NSJSONWritingPrettyPrinted error:&e];
    return data && [data writeToFile:CPUPath(h, @"cpu-host-state.json") options:NSDataWritingAtomic error:&e];
}

static void CPULog(CPUSceneDelegate *h, NSString *line) {
    NSString *p = CPUPath(h, @"cpu-host.log");
    NSFileHandle *f = [NSFileHandle fileHandleForWritingAtPath:p];
    if (!f) { [line writeToFile:p atomically:YES encoding:NSUTF8StringEncoding error:nil]; return; }
    [f seekToEndOfFile];
    NSString *r = [line stringByAppendingString:@"\n"];
    [f writeData:[r dataUsingEncoding:NSUTF8StringEncoding]];
    [f closeFile];
}

static void CPUFail(CPUSceneDelegate *h, NSString *reason) {
    @synchronized(h) {
        if (h.failed || h.completed) return;
        h.failed = YES; CPULog(h, [NSString stringWithFormat:@"failed: %@", reason]);
        CPUWrite(h, @"failed", @"fail", reason);
    }
    if (qemu_ios_ui_ready()) qemu_ios_ui_quit();
}

static void *CPUEngine(void *opaque) {
    @autoreleasepool {
        CPUSceneDelegate *h = (__bridge CPUSceneDelegate *)opaque;
        NSArray<NSString *> *a = @[
            @"CPUHost", @"-M",
            [NSString stringWithFormat:@"iPod-Touch,bootrom=%@,nor=%@,nand=%@,amc-mode=handshake", h.romPath, h.norPath, h.nandPath],
            @"-accel", @"tcg,thread=multi", @"-display", @"none",
            @"-monitor", @"none", @"-serial", @"none", @"-nic", @"none",
            @"-audio", @"driver=none", @"-semihosting-config", @"enable=on,target=native,chardev=sh",
            [NSString stringWithFormat:@"-chardev"], [NSString stringWithFormat:@"socket,id=sh,fd=%d,server=off", h.qemuFD]
        ];
        char **argv = calloc(a.count + 1, sizeof(char *));
        int status = -1;
        CPULog(h, [@"engine args:\n" stringByAppendingString:[a componentsJoinedByString:@"\n"]]);
        if (argv) {
            BOOL ok = YES;
            for (NSUInteger i = 0; i < a.count; i++) { argv[i] = strdup(a[i].UTF8String); if (!argv[i]) ok = NO; }
            if (ok) status = qemu_ios_main((int)a.count, argv);
            for (NSUInteger i = 0; i < a.count; i++) free(argv[i]);
            free(argv);
        }
        @synchronized(h) { h.engineStatus = status; h.engineReturned = YES; }
    }
    return NULL;
}

static BOOL CPUWaitEngine(CPUSceneDelegate *h) {
    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:30.0];
    while ([deadline timeIntervalSinceNow] > 0) {
        BOOL returned; @synchronized(h) { returned = h.engineReturned; }
        if (returned) {
            int r = pthread_join(h.engineThread, NULL);
            if (r) { CPUFail(h, [NSString stringWithFormat:@"pthread_join failed: %d", r]); return NO; }
            h.engineJoined = YES;
            return YES;
        }
        [NSThread sleepForTimeInterval:0.1];
    }
    CPUFail(h, @"engine did not exit after qemu_ios_ui_quit");
    pthread_detach(h.engineThread);
    return NO;
}

static void CPUWorker(CPUSceneDelegate *h) {
    struct timeval tv = {.tv_sec = 120, .tv_usec = 0};
    setsockopt(h.hostFD, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));
    const char *expected = CPUExpected.UTF8String;
    for (NSUInteger i = 0; i < CPUExpected.length; i++) {
        char c = 0;
        if (recv(h.hostFD, &c, 1, MSG_WAITALL) != 1 || c != expected[i]) {
            CPUFail(h, [NSString stringWithFormat:@"unexpected verdict byte at %lu", (unsigned long)i]); return;
        }
        @synchronized(h) { [h.stream appendFormat:@"%c", c]; }
    }
    /* The derived ROM is deliberately blocked in SYS_READC here. Feed one
     * byte to release that barrier, then request the real QEMU quit path. */
    char release = 0; if (send(h.hostFD, &release, 1, 0) != 1) { CPUFail(h, @"read barrier release failed"); return; }
    if (qemu_ios_ui_ready()) qemu_ios_ui_quit();
    if (!CPUWaitEngine(h)) return;
    @synchronized(h) {
        if (!h.failed && h.engineReturned && h.engineStatus == 0 &&
            [h.stream isEqualToString:CPUExpected]) {
            if (!CPUWrite(h, @"completed", @"pass", nil)) CPUFail(h, @"cannot write completion state");
            else { h.completed = YES; CPULog(h, @"completed: semihost=abcdefghijklmnopqrstuvwxyzzzE engineExited=true engineExit=0 pthread_join=0"); }
        } else if (!h.failed) CPUFail(h, @"engine returned nonzero or verdict mismatch");
    }
}

@implementation CPUSceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    (void)session; (void)options; if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.documents = [NSHomeDirectory() stringByAppendingPathComponent:@"Documents"];
    [[NSFileManager defaultManager] createDirectoryAtPath:self.documents withIntermediateDirectories:YES attributes:nil error:nil];
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [UIViewController new]; self.window.rootViewController.view.backgroundColor = UIColor.blackColor;
    [self.window makeKeyAndVisible]; self.hostFD = -1; self.qemuFD = -1; self.engineStatus = -999; self.stream = [NSMutableString string];
}
- (void)sceneDidBecomeActive:(UIScene *)scene { (void)scene; static dispatch_once_t once; dispatch_once(&once, ^{ [self startCPU]; }); }
- (void)startCPU {
    NSString *rom = [[NSBundle mainBundle] pathForResource:@"cpu" ofType:@"rom"]; if (!rom) { CPUFail(self, @"cpu.rom missing"); return; }
    NSString *tmp = [NSTemporaryDirectory() stringByAppendingPathComponent:[NSString stringWithFormat:@"cpu-host-%@", NSUUID.UUID.UUIDString]];
    [[NSFileManager defaultManager] createDirectoryAtPath:tmp withIntermediateDirectories:YES attributes:nil error:nil];
    self.romPath = [self.documents stringByAppendingPathComponent:@"cpu.rom"];
    if (![[NSFileManager defaultManager] copyItemAtPath:rom toPath:self.romPath error:nil]) { CPUFail(self, @"cannot copy cpu.rom"); return; }
    self.norPath = [tmp stringByAppendingPathComponent:@"nor.bin"]; self.nandPath = [tmp stringByAppendingPathComponent:@"nand"];
    if (![[NSMutableData dataWithLength:1024u*1024u] writeToFile:self.norPath atomically:YES] || ![[NSFileManager defaultManager] createDirectoryAtPath:self.nandPath withIntermediateDirectories:YES attributes:nil error:nil]) { CPUFail(self, @"cannot create storage fixtures"); return; }
    FILE *f = freopen(CPUPath(self, @"cpu-host.log").fileSystemRepresentation, "a", stderr);
    FILE *out = freopen(CPUPath(self, @"cpu-host.log").fileSystemRepresentation, "a", stdout);
    if (!f || !out) { CPUFail(self, @"cannot redirect log"); return; }
    setvbuf(stderr, NULL, _IOLBF, 0); setvbuf(stdout, NULL, _IOLBF, 0);
    int s[2] = {-1,-1}; if (socketpair(AF_UNIX, SOCK_STREAM, 0, s)) { CPUFail(self, @"socketpair failed"); return; } self.hostFD=s[0]; self.qemuFD=s[1];
#ifdef SO_NOSIGPIPE
    int noSIGPIPE = 1; if (setsockopt(self.hostFD, SOL_SOCKET, SO_NOSIGPIPE, &noSIGPIPE, sizeof(noSIGPIPE)) != 0 || setsockopt(self.qemuFD, SOL_SOCKET, SO_NOSIGPIPE, &noSIGPIPE, sizeof(noSIGPIPE)) != 0) { CPUFail(self, @"SO_NOSIGPIPE failed"); return; }
#endif
    pthread_attr_t attr; if (pthread_attr_init(&attr) != 0 || pthread_attr_setstacksize(&attr, 8u*1024u*1024u) != 0) { CPUFail(self, @"cannot set 8 MiB engine stack"); return; }
    CPUWrite(self, @"running", @"pending", nil);
    int createResult = pthread_create(&_engineThread, &attr, CPUEngine, (__bridge void *)self); pthread_attr_destroy(&attr);
    if (createResult != 0) { CPUFail(self, [NSString stringWithFormat:@"pthread_create failed: %d", createResult]); return; }
    self.engineStarted=YES;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{ @autoreleasepool { CPUWorker(self); if (self.hostFD >= 0) { close(self.hostFD); self.hostFD=-1; } if (self.qemuFD >= 0) { close(self.qemuFD); self.qemuFD=-1; } } });
}
@end
@implementation CPUAppDelegate
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options { (void)application;(void)options; return YES; }
- (UISceneConfiguration *)application:(UIApplication *)application configurationForConnectingSceneSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options { (void)application;(void)options; UISceneConfiguration *c=[[UISceneConfiguration alloc] initWithName:@"CPUHost" sessionRole:session.role]; c.delegateClass=CPUSceneDelegate.class; return c; }
@end
int main(int argc,char *argv[]){ @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass(CPUAppDelegate.class)); } }
