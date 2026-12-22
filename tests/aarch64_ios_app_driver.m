#import <UIKit/UIKit.h>
#import <Foundation/Foundation.h>
#include <dlfcn.h>
#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int (*QemuMainFn)(int argc, char **argv);
typedef void (*BindBridgeFn)(void *host);
typedef int (*CreateBridgeFn)(const void *config, void **host);
typedef void (*DestroyBridgeFn)(void *host);
typedef int (*LoadElfFn)(void *host, const void *image, size_t size);
typedef int (*SetJitReadyFn)(void *host, bool ready);
typedef int (*PrepareBridgeFn)(void *host);
typedef int (*BridgeStateFn)(const void *host);
typedef int (*BridgeExitFn)(const void *host);
typedef int (*BridgeErrorFn)(const void *host);

enum {
    HostBridgeNew = 0,
    HostBridgeLoaded = 1,
    HostBridgeReady = 2,
    HostBridgeRunning = 3,
    HostBridgeExited = 4,
    HostBridgeFailed = 5,
};

typedef void (*BridgeConsoleFn)(void *opaque, uint8_t byte);
typedef void (*BridgeStateChangedFn)(void *opaque, int state);

struct HostBridgeConfig {
    uint64_t ram_base;
    uint64_t ram_size;
    bool translator_uses_jit;
    bool jit_ready;
    BridgeConsoleFn console;
    BridgeStateChangedFn state_changed;
    void *opaque;
};

@interface AArch64HostScene : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@property(nonatomic, copy) NSString *documents;
@property(nonatomic, strong) NSMutableString *engineLog;
@property(nonatomic, strong) NSMutableString *bridgeLog;
@property(nonatomic, copy) NSString *failure;
@property(nonatomic) pthread_t engineThread;
@property(nonatomic) int engineStatus;
@property(nonatomic) int bridgeState;
@property(nonatomic) int bridgeExitStatus;
@property(nonatomic) int bridgeError;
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
    }
}

static void HostBridgeStateChanged(void *opaque, int state)
{
    AArch64HostScene *host = (__bridge AArch64HostScene *)opaque;
    @synchronized (host) {
        host.bridgeState = state;
    }
}

static void HostWriteState(AArch64HostScene *host, NSString *phase,
                           NSString *result, NSString *reason)
{
    NSString *bridgeOutput;
    @synchronized (host) {
        bridgeOutput = [host.bridgeLog copy] ?: @"";
    }
    NSDictionary *state = @{
        @"phase": phase ?: @"failed",
        @"result": result ?: @"fail",
        @"reason": reason ?: @"",
        @"engine_returned": @(host.returned),
        @"engine_exit_status": @(host.engineStatus),
        @"engine_joined": @(host.joined),
        @"guest_output": host.engineLog ?: @"",
        @"bridge_output": bridgeOutput,
        @"bridge_state": @(host.bridgeState),
        @"bridge_exit_status": @(host.bridgeExitStatus),
        @"bridge_error": @(host.bridgeError),
        @"bridge_exited": @(host.bridgeState == HostBridgeExited),
        @"guest_executed": @([host.engineLog containsString:@"ABC"] &&
                             [bridgeOutput isEqualToString:@"ABC"]),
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
        BindBridgeFn bindBridge =
            (BindBridgeFn)dlsym(handle, "qemu_ios_bind_host_bridge");
        CreateBridgeFn createBridge =
            (CreateBridgeFn)dlsym(handle, "onios_aarch64_host_create");
        DestroyBridgeFn destroyBridge =
            (DestroyBridgeFn)dlsym(handle, "onios_aarch64_host_destroy");
        LoadElfFn loadElf =
            (LoadElfFn)dlsym(handle, "onios_aarch64_host_load_elf");
        SetJitReadyFn setJitReady =
            (SetJitReadyFn)dlsym(handle, "onios_aarch64_host_set_jit_ready");
        PrepareBridgeFn prepareBridge =
            (PrepareBridgeFn)dlsym(handle, "onios_aarch64_host_prepare");
        BridgeStateFn bridgeState =
            (BridgeStateFn)dlsym(handle, "onios_aarch64_host_state");
        BridgeExitFn bridgeExit =
            (BridgeExitFn)dlsym(handle, "onios_aarch64_host_exit_status");
        BridgeErrorFn bridgeError =
            (BridgeErrorFn)dlsym(handle, "onios_aarch64_host_error");
        if (!runQemu || !bindBridge || !createBridge || !destroyBridge ||
            !loadElf || !setJitReady || !prepareBridge || !bridgeState ||
            !bridgeExit || !bridgeError) {
            @synchronized (host) {
                host.failure = @"AArch64 QEMU or host-bridge symbol is missing";
                host.returned = YES;
            }
            dlclose(handle);
            return NULL;
        }

        NSData *image = [NSData dataWithContentsOfFile:rom];
        if (!image.length) {
            @synchronized (host) {
                host.failure = @"cannot read firmware-arm64-guest.elf";
                host.returned = YES;
            }
            dlclose(handle);
            return NULL;
        }
        struct HostBridgeConfig config = {
            .ram_base = 0x40000000,
            .ram_size = 128u * 1024u * 1024u,
            .translator_uses_jit = true,
            .jit_ready = false,
            .console = HostBridgeConsole,
            .state_changed = HostBridgeStateChanged,
            .opaque = (__bridge void *)host,
        };
        void *bridge = NULL;
        int bridgeStatus = createBridge(&config, &bridge);
        if (!bridgeStatus) {
            bridgeStatus = loadElf(bridge, image.bytes, image.length);
        }
        if (!bridgeStatus) {
            /* This is the iOS27 Simulator proof: TCG's executable mapping is
             * available to this process. A physical-device provider must keep
             * jit_ready false until StikJIT reports region preparation. */
            bridgeStatus = setJitReady(bridge, true);
        }
        if (!bridgeStatus) {
            bridgeStatus = prepareBridge(bridge);
        }
        if (bridgeStatus) {
            @synchronized (host) {
                host.failure = [NSString stringWithFormat:
                    @"host bridge rejected ELF/JIT preparation: %d", bridgeStatus];
                host.bridgeState = bridgeState(bridge);
                host.bridgeError = bridgeError(bridge);
                host.returned = YES;
            }
            destroyBridge(bridge);
            dlclose(handle);
            return NULL;
        }
        bindBridge(bridge);

        char *arguments[] = {
            "qemu-system-aarch64", "-machine", "virt,virtualization=off",
            "-cpu", "max", "-m", "128M", "-display", "none",
            "-monitor", "none", "-serial", "none", "-nic", "none",
            "-semihosting-config", "enable=on,target=native",
            "-kernel", (char *)rom.fileSystemRepresentation, NULL,
        };
        int status = runQemu(19, arguments);
        @synchronized (host) {
            host.bridgeState = bridgeState(bridge);
            host.bridgeExitStatus = bridgeExit(bridge);
            host.bridgeError = bridgeError(bridge);
        }
        bindBridge(NULL);
        destroyBridge(bridge);
        dlclose(handle);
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
    HostReadEngineLog(host);
    BOOL outputOK = [host.engineLog containsString:@"ABC"];
    NSString *bridgeOutput;
    @synchronized (host) {
        bridgeOutput = [host.bridgeLog copy] ?: @"";
    }
    if (host.failure.length) {
        HostWriteState(host, @"failed", @"fail", host.failure);
    } else if (joined != 0) {
        HostWriteState(host, @"failed", @"fail",
                       [NSString stringWithFormat:@"pthread_join failed: %d", joined]);
    } else if (!host.returned || host.engineStatus != 0) {
        HostWriteState(host, @"failed", @"fail",
                       [NSString stringWithFormat:@"QEMU returned %d", host.engineStatus]);
    } else if (!outputOK) {
        HostWriteState(host, @"failed", @"fail",
                       @"guest did not emit the authored ABC semihost marker");
    } else if (host.bridgeState != HostBridgeExited ||
               host.bridgeExitStatus != 0 || host.bridgeError != 0) {
        HostWriteState(host, @"failed", @"fail",
                       [NSString stringWithFormat:
                           @"host bridge did not observe a clean guest exit: "
                           @"state=%d exit=%d error=%d",
                           host.bridgeState, host.bridgeExitStatus,
                           host.bridgeError]);
    } else if (![bridgeOutput isEqualToString:@"ABC"]) {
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
    self.bridgeState = HostBridgeNew;
    self.bridgeExitStatus = -1;
    self.bridgeError = -1;
    self.bridgeLog = [NSMutableString string];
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
    }
    if (!error) {
        error = pthread_create(&_engineThread, &attributes, HostEngine,
                               (__bridge void *)self);
    }
    pthread_attr_destroy(&attributes);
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
