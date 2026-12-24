#import <UIKit/UIKit.h>
#import <Foundation/Foundation.h>
#include "../firmware/engine/aarch64_host_bridge.h"
#include <dlfcn.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int (*QemuMainFn)(int argc, char **argv);
typedef int (*QemuUiTouchFn)(unsigned slot,
                             enum onios_aarch64_touch_action action,
                             uint16_t x, uint16_t y);
typedef void (*BindBridgeFn)(struct onios_aarch64_host *host);
typedef __typeof__(&onios_aarch64_host_create) CreateBridgeFn;
typedef __typeof__(&onios_aarch64_host_destroy) DestroyBridgeFn;
typedef __typeof__(&onios_aarch64_host_state) BridgeStateFn;
typedef __typeof__(&onios_aarch64_host_exit_status) BridgeExitFn;
typedef __typeof__(&onios_aarch64_host_error) BridgeErrorFn;
typedef __typeof__(&onios_aarch64_host_full_system) BridgeFullSystemFn;

@interface AArch64HostScene : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@property(nonatomic, copy) NSString *documents;
@property(nonatomic, strong) NSMutableString *engineLog;
@property(nonatomic, strong) NSMutableString *bridgeLog;
@property(nonatomic, strong) NSMutableArray<NSNumber *> *bridgeTransitions;
@property(nonatomic) QemuUiTouchFn qemuUiTouch;
@property(nonatomic, copy) NSString *failure;
@property(nonatomic) pthread_t engineThread;
@property(nonatomic) int engineStatus;
@property(nonatomic) enum onios_aarch64_host_state bridgeState;
@property(nonatomic) int bridgeExitStatus;
@property(nonatomic) int bridgeError;
@property(nonatomic) BOOL bridgeFullSystem;
@property(nonatomic) BOOL touchRequestsQueued;
@property(nonatomic) BOOL guestTouchVerified;
@property(nonatomic) BOOL started;
@property(nonatomic) BOOL returned;
@property(nonatomic) BOOL joined;
@end

@interface AArch64HostApp : UIResponder <UIApplicationDelegate>
@end

static NSString *HostPath(AArch64HostScene *host, NSString *name)
{
    return [host.documents stringByAppendingPathComponent:name];
}

static void HostBridgeConsole(void *opaque, uint8_t byte)
{
    AArch64HostScene *host = (__bridge AArch64HostScene *)opaque;
    @synchronized (host) {
        if (!host.bridgeLog) {
            host.bridgeLog = [NSMutableString string];
        }
        [host.bridgeLog appendFormat:@"%c", byte];
        if (byte == 'D') {
            /* The authored guest emits D only after validating the input
             * sequence and final release in its virtio used ring. */
            host.guestTouchVerified = YES;
        }
    }
    if (byte == 'T') {
        static const struct {
            enum onios_aarch64_touch_action action;
            uint16_t x;
            uint16_t y;
        } gesture[] = {
            {ONIOS_AARCH64_TOUCH_BEGIN, 12000, 17000},
            {ONIOS_AARCH64_TOUCH_UPDATE, 39000, 45000},
            {ONIOS_AARCH64_TOUCH_END, 39000, 45000},
        };
        QemuUiTouchFn queue = host.qemuUiTouch;
        BOOL queued = queue != NULL;
        for (size_t index = 0; queued &&
             index < sizeof(gesture) / sizeof(gesture[0]); ++index) {
            queued = queue(0, gesture[index].action,
                           gesture[index].x, gesture[index].y) == 0;
        }
        @synchronized (host) {
            host.touchRequestsQueued = queued;
            if (!queued && !host.failure) {
                host.failure = @"could not enqueue authored multi-touch gesture";
            }
        }
    }
}

static void HostBridgeStateChanged(void *opaque, enum onios_aarch64_host_state state)
{
    AArch64HostScene *host = (__bridge AArch64HostScene *)opaque;
    @synchronized (host) {
        host.bridgeState = state;
        [host.bridgeTransitions addObject:@(state)];
    }
}

static NSArray<NSNumber *> *HostExpectedTransitions(void)
{
    return @[@(ONIOS_AARCH64_HOST_READY), @(ONIOS_AARCH64_HOST_RUNNING),
             @(ONIOS_AARCH64_HOST_EXITED)];
}

static void HostWriteState(AArch64HostScene *host, NSString *phase,
                           NSString *result, NSString *reason)
{
    NSString *bridgeOutput;
    NSArray<NSNumber *> *bridgeTransitions;
    @synchronized (host) {
        bridgeOutput = [host.bridgeLog copy] ?: @"";
        bridgeTransitions = [host.bridgeTransitions copy] ?: @[];
    }
    NSDictionary *state = @{
        @"phase": phase ?: @"failed",
        @"result": result ?: @"fail",
        @"reason": reason ?: @"",
        @"engine_returned": host.returned ? @YES : @NO,
        @"engine_exit_status": @(host.engineStatus),
        @"engine_joined": host.joined ? @YES : @NO,
        @"guest_output": host.engineLog ?: @"",
        @"bridge_output": bridgeOutput,
        @"bridge_transitions": bridgeTransitions,
        @"bridge_state": @(host.bridgeState),
        @"bridge_exit_status": @(host.bridgeExitStatus),
        @"bridge_error": @(host.bridgeError),
        @"bridge_full_system": host.bridgeFullSystem ? @YES : @NO,
        @"bridge_exited": host.bridgeState == ONIOS_AARCH64_HOST_EXITED ? @YES : @NO,
        @"touch_requests_queued": host.touchRequestsQueued ? @YES : @NO,
        @"guest_touch_verified": host.guestTouchVerified ? @YES : @NO,
        @"guest_executed": ([host.engineLog containsString:@"ABCTD"] &&
                             [bridgeOutput isEqualToString:@"ABCTD"]) ? @YES : @NO,
        @"ios27_application_tested": @YES,
        @"physical_device": @NO,
        @"apple_firmware_executed": @NO,
    };
    NSData *data = [NSJSONSerialization dataWithJSONObject:state
                                                   options:NSJSONWritingPrettyPrinted
                                                     error:nil];
    [data writeToFile:HostPath(host, @"aarch64-host-state.json")
              atomically:YES];
}

static void HostReadEngineLog(AArch64HostScene *host)
{
    NSString *text = [NSString stringWithContentsOfFile:HostPath(host, @"aarch64-host.log")
                                               encoding:NSUTF8StringEncoding
                                                  error:nil];
    @synchronized (host) {
        host.engineLog = [(text ?: @"") mutableCopy];
    }
}

static void *HostEngine(void *opaque)
{
    @autoreleasepool {
        AArch64HostScene *host = (__bridge AArch64HostScene *)opaque;
        NSString *log = HostPath(host, @"aarch64-host.log");
        FILE *out = freopen(log.fileSystemRepresentation, "a", stdout);
        FILE *err = freopen(log.fileSystemRepresentation, "a", stderr);
        if (!out || !err) {
            @synchronized (host) {
                host.failure = @"cannot redirect QEMU console";
                host.returned = YES;
            }
            return NULL;
        }
        setvbuf(stdout, NULL, _IOLBF, 0);
        setvbuf(stderr, NULL, _IOLBF, 0);

        NSString *library = [[NSBundle mainBundle].privateFrameworksPath
            stringByAppendingPathComponent:@"libAArch64System.dylib"];
        NSString *rom = [[NSBundle mainBundle] pathForResource:@"firmware-arm64-guest"
                                                         ofType:@"elf"];
        if (!rom) {
            @synchronized (host) {
                host.failure = @"firmware-arm64-guest.elf is missing";
                host.returned = YES;
            }
            return NULL;
        }

        void *handle = dlopen(library.fileSystemRepresentation, RTLD_NOW | RTLD_LOCAL);
        if (!handle) {
            const char *error = dlerror();
            @synchronized (host) {
                host.failure = [NSString stringWithFormat:@"dlopen failed: %s",
                                error ?: "unknown error"];
                host.returned = YES;
            }
            return NULL;
        }
        QemuMainFn runQemu = (QemuMainFn)dlsym(handle, "qemu_ios_main");
        QemuUiTouchFn queueGuestTouch =
            (QemuUiTouchFn)dlsym(handle, "qemu_ios_ui_touch");
        BindBridgeFn bindBridge =
            (BindBridgeFn)dlsym(handle, "qemu_ios_bind_host_bridge");
        int (*jitRegionsReady)(void) =
            (int (*)(void))dlsym(handle, "qemu_ios_jit_regions_ready");
        CreateBridgeFn createBridge =
            (CreateBridgeFn)dlsym(handle, "onios_aarch64_host_create");
        DestroyBridgeFn destroyBridge =
            (DestroyBridgeFn)dlsym(handle, "onios_aarch64_host_destroy");
        BridgeStateFn bridgeState =
            (BridgeStateFn)dlsym(handle, "onios_aarch64_host_state");
        BridgeExitFn bridgeExit =
            (BridgeExitFn)dlsym(handle, "onios_aarch64_host_exit_status");
        BridgeErrorFn bridgeError =
            (BridgeErrorFn)dlsym(handle, "onios_aarch64_host_error");
        BridgeFullSystemFn bridgeFullSystem =
            (BridgeFullSystemFn)dlsym(handle, "onios_aarch64_host_full_system");
        if (!runQemu || !queueGuestTouch || !bindBridge || !jitRegionsReady || !createBridge ||
            !destroyBridge || !bridgeState || !bridgeExit || !bridgeError ||
            !bridgeFullSystem) {
            @synchronized (host) {
                host.failure = @"AArch64 QEMU or host-bridge symbol is missing";
                host.returned = YES;
            }
            dlclose(handle);
            return NULL;
        }

        /* This probe exercises QEMU's actual full-system CPU/JIT bridge path.
         * QEMU's virt machine loads the authored ELF through -kernel below;
         * the host bridge must not allocate RAM or pre-load the ELF itself. */
        struct onios_aarch64_host_config config = {
            .translator_uses_jit = true,
            /* Open only via QEMU's real TCG region-ready callback. */
            .jit_ready = false,
            .console = HostBridgeConsole,
            .state_changed = HostBridgeStateChanged,
            .opaque = (__bridge void *)host,
            .full_system = true,
        };
        struct onios_aarch64_host *bridge = NULL;
        int bridgeStatus = createBridge(&config, &bridge);
        if (!bridgeStatus && !bridgeFullSystem(bridge)) bridgeStatus = -28;
        if (bridgeStatus) {
            @synchronized (host) {
                host.failure = [NSString stringWithFormat:
                    @"failed to create full-system host bridge: %d", bridgeStatus];
                host.bridgeState = bridgeState(bridge);
                host.bridgeError = bridgeError(bridge);
                host.returned = YES;
            }
            destroyBridge(bridge);
            dlclose(handle);
            return NULL;
        }
        host.bridgeFullSystem = YES;
        host.qemuUiTouch = queueGuestTouch;
        bindBridge(bridge);

        char *arguments[] = {
            "qemu-system-aarch64", "-machine", "virt,virtualization=off",
            "-accel", "tcg", "-cpu", "max", "-m", "128M", "-display", "none",
            "-monitor", "none", "-serial", "none", "-nic", "none",
            "-device", "ramfb", "-device", "virtio-multitouch-device",
            "-global", "virtio-mmio.force-legacy=false",
            "-semihosting-config", "enable=on,target=native",
            "-kernel", (char *)rom.fileSystemRepresentation, NULL,
        };
        int status = runQemu((int)(sizeof(arguments) / sizeof(arguments[0]) - 1),
                             arguments);
        fflush(stdout);
        fflush(stderr);
        @synchronized (host) {
            host.bridgeState = bridgeState(bridge);
            host.bridgeExitStatus = bridgeExit(bridge);
            host.bridgeError = bridgeError(bridge);
        }
        bindBridge(NULL);
        destroyBridge(bridge);
        /* qemu_cleanup() can leave a halted MTTCG vCPU waiting in the QEMU
         * image, just as stock system/main.c exits immediately after cleanup.
         * This one-shot test relies on Simulator process teardown to release
         * it; unloading its dylib here could leave a thread in unmapped code. */
        @synchronized (host) {
            host.engineStatus = status;
            host.returned = YES;
        }
    }
    return NULL;
}

static void HostFinish(AArch64HostScene *host)
{
    int joined = pthread_join(host.engineThread, NULL);
    host.joined = joined == 0;
    if (joined != 0) {
        HostWriteState(host, @"failed", @"fail",
                       [NSString stringWithFormat:@"pthread_join failed: %d", joined]);
        return;
    }
    HostReadEngineLog(host);
    BOOL outputOK = [host.engineLog containsString:@"ABCTD"];
    NSString *bridgeOutput;
    @synchronized (host) {
        bridgeOutput = [host.bridgeLog copy] ?: @"";
    }
    if (host.failure.length) {
        HostWriteState(host, @"failed", @"fail", host.failure);
    } else if (!host.returned || host.engineStatus != 0) {
        HostWriteState(host, @"failed", @"fail",
                       [NSString stringWithFormat:@"QEMU returned %d", host.engineStatus]);
    } else if (!outputOK) {
        HostWriteState(host, @"failed", @"fail",
                       @"guest did not verify and emit the authored multi-touch marker sequence");
    } else if (!host.bridgeFullSystem ||
               ![host.bridgeTransitions isEqualToArray:HostExpectedTransitions()]) {
        HostWriteState(host, @"failed", @"fail",
                       @"host did not observe full-system READY, RUNNING, EXITED");
    } else if (host.bridgeState != ONIOS_AARCH64_HOST_EXITED ||
               host.bridgeExitStatus != 0 || host.bridgeError != 0) {
        HostWriteState(host, @"failed", @"fail",
                       [NSString stringWithFormat:
                           @"host bridge did not observe a clean guest exit: "
                           @"state=%d exit=%d error=%d",
                           (int)host.bridgeState, host.bridgeExitStatus,
                           host.bridgeError]);
    } else if (!host.touchRequestsQueued || !host.guestTouchVerified) {
        HostWriteState(host, @"failed", @"fail",
                       @"guest did not consume and verify the multi-touch gesture");
    } else if (![bridgeOutput isEqualToString:@"ABCTD"]) {
        HostWriteState(host, @"failed", @"fail",
                       [NSString stringWithFormat:
                           @"host bridge console mismatch: %@", bridgeOutput]);
    } else {
        HostWriteState(host, @"completed", @"pass", nil);
    }
}

@implementation AArch64HostScene
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session
      options:(UISceneConnectionOptions *)options
{
    (void)session;
    (void)options;
    if (![scene isKindOfClass:UIWindowScene.class]) {
        return;
    }
    self.documents = [NSHomeDirectory() stringByAppendingPathComponent:@"Documents"];
    [[NSFileManager defaultManager] createDirectoryAtPath:self.documents
                              withIntermediateDirectories:YES
                                               attributes:nil
                                                    error:nil];
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [UIViewController new];
    self.window.rootViewController.view.backgroundColor = UIColor.blackColor;
    [self.window makeKeyAndVisible];
    self.engineStatus = -999;
    self.bridgeState = ONIOS_AARCH64_HOST_NEW;
    self.bridgeExitStatus = -1;
    self.bridgeError = -1;
    self.bridgeLog = [NSMutableString string];
    self.bridgeTransitions = [NSMutableArray array];
}

- (void)sceneDidBecomeActive:(UIScene *)scene
{
    (void)scene;
    if (self.started) {
        return;
    }
    self.started = YES;
    HostWriteState(self, @"running", @"pending", nil);
    pthread_attr_t attributes;
    int error = pthread_attr_init(&attributes);
    if (!error) {
        error = pthread_attr_setstacksize(&attributes, 8u * 1024u * 1024u);
        if (!error) {
            error = pthread_create(&_engineThread, &attributes, HostEngine,
                                   (__bridge void *)self);
        }
        pthread_attr_destroy(&attributes);
    }
    if (error) {
        HostWriteState(self, @"failed", @"fail",
                       [NSString stringWithFormat:@"pthread_create failed: %d", error]);
        return;
    }
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        @autoreleasepool {
            HostFinish(self);
        }
    });
}
@end

@implementation AArch64HostApp
- (BOOL)application:(UIApplication *)application
    didFinishLaunchingWithOptions:(NSDictionary *)options
{
    (void)application;
    (void)options;
    return YES;
}
- (UISceneConfiguration *)application:(UIApplication *)application
    configurationForConnectingSceneSession:(UISceneSession *)session
                                   options:(UISceneConnectionOptions *)options
{
    (void)application;
    (void)options;
    UISceneConfiguration *configuration =
        [[UISceneConfiguration alloc] initWithName:@"AArch64Host"
                                      sessionRole:session.role];
    configuration.delegateClass = AArch64HostScene.class;
    return configuration;
}
@end

int main(int argc, char *argv[])
{
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil,
                                 NSStringFromClass(AArch64HostApp.class));
    }
}
