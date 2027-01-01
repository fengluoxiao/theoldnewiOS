// SPDX-License-Identifier: GPL-2.0-or-later
#import <TargetConditionals.h>
#if !TARGET_OS_SIMULATOR || !defined(ONF_ANDARIUM_SIMULATOR_FIXTURE)
#error Build this authored loader only in the Andarium iOS Simulator test target
#endif

#import <MetalKit/MetalKit.h>
#import <QuartzCore/CAMetalLayer.h>
#import <UIKit/UIKit.h>
#import "AndariumRuntime.h"
#import "KernariumRuntimeLoader.h"
#import "firmware-andarium-battery-fixture.h"
#import "firmware-andarium-metal-fixture.h"
#import "firmware-andarium-status-fixture.h"
#include <cerrno>
#include <chrono>
#include <condition_variable>
#include <limits>
#include <mutex>

extern "C" id<ONFGuestRuntimeBackend>
ONFMakeAndariumSimulatorFixture(id<MTLDevice>, NSURL *, NSURL *);

namespace {
constexpr int stoppedStatus = -81;
NSString *const stateFile = @"andarium-fixture-state.json";
NSString *const commandFile = @"andarium-fixture-command.json";
NSString *const releaseText = @"OldNewFirmware authored release sentinel\n";
NSString *const diskText = @"OldNewFirmware authored writable data sentinel\n";

// Modeled callbacks only. The adapter is responsible for every loader call;
// the verification script checks this journal and actual Simulator screenshots.
std::mutex fixtureLock;
std::condition_variable fixtureStopped;
bool fixtureRunning = false;
bool fixtureStop = false;
bool fixtureSynced = false;
uint64_t fixtureFrames = 0;
NSString *fixtureError;
NSDictionary *fixtureMetalReadback;
id<MTLDevice> fixtureMetalDevice;
NSString *expectedReleasePath;
NSString *expectedDiskPath;
NSMutableArray<NSString *> *fixtureEvents;
}

@interface AndariumFixtureRenderer : NSObject <MTKViewDelegate>
@property(nonatomic, strong) id<MTLCommandQueue> queue;
@property(nonatomic) uint64_t desiredFrame;
@property(nonatomic) uint64_t submittedFrame;
- (void)tryDraw:(MTKView *)view frame:(uint64_t)frame attempts:(unsigned)attempts;
@end

@implementation AndariumFixtureRenderer
- (void)mtkView:(MTKView *)view drawableSizeWillChange:(CGSize)size {}

- (void)drawInMTKView:(MTKView *)view {
    uint64_t frame = self.desiredFrame;
    if (!frame || frame <= self.submittedFrame) return;
    MTLRenderPassDescriptor *pass = view.currentRenderPassDescriptor;
    id<CAMetalDrawable> drawable = view.currentDrawable;
    id<MTLCommandBuffer> buffer = [self.queue commandBuffer];
    if (!pass || !drawable || !buffer) return;
    MTLRenderPassColorAttachmentDescriptor *attachment = pass.colorAttachments[0];
    attachment.loadAction = MTLLoadActionClear;
    attachment.storeAction = MTLStoreActionStore;
    attachment.clearColor = frame == 1 ? MTLClearColorMake(1, 0, 0, 1) : MTLClearColorMake(0, 1, 0, 1);
    id<MTLRenderCommandEncoder> encoder = [buffer renderCommandEncoderWithDescriptor:pass];
    if (!encoder) return;
    [encoder endEncoding];
    self.submittedFrame = frame;
    [buffer presentDrawable:drawable];
    [buffer addCompletedHandler:^(id<MTLCommandBuffer> completed) {
        std::lock_guard<std::mutex> guard(fixtureLock);
        if (completed.status != MTLCommandBufferStatusCompleted) {
            fixtureError = completed.error.localizedDescription ?: @"Metal command did not complete";
            return;
        }
        fixtureFrames = frame;
        [fixtureEvents addObject:frame == 1 ? @"frame-1" : @"frame-2"];
    }];
    [buffer commit];
}

- (void)tryDraw:(MTKView *)view frame:(uint64_t)frame attempts:(unsigned)attempts {
    self.desiredFrame = frame;
    [view draw];
    if (self.submittedFrame == frame) return;
    if (attempts > 1) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 50 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
            [self tryDraw:view frame:frame attempts:attempts - 1];
        });
    } else {
        std::lock_guard<std::mutex> guard(fixtureLock);
        fixtureError = @"Metal view did not supply a drawable";
    }
}
@end

namespace {
// Accessed only on the main queue. MTKView's delegate is not an owning reference.
AndariumFixtureRenderer *fixtureRenderer;
MTKView *fixtureView;
}

int kernarium_runtime_loader_select(uint32_t flavor) {
    if (flavor != KERNARIUM_RUNTIME_GUEST_ANDROID || NSThread.isMainThread) return -EINVAL;
    std::lock_guard<std::mutex> guard(fixtureLock);
    [fixtureEvents addObject:@"select"];
    return 0;
}

uint32_t kernarium_runtime_loader_guest_memory_admitted(uint32_t memoryMiB) {
    return memoryMiB > 0 ? 1 : 0;
}

kernarium_memory_entitlements kernarium_runtime_loader_memory_entitlements(void) {
    return {}; // The fixture cannot provide the real device's process capability.
}

kernarium_launch_memory_set kernarium_runtime_loader_launch_memory_set(void) {
    return {61, 67, 71};
}

int kernarium_runtime_loader_plan_gpu_budget(uint32_t memoryMiB, uint32_t processors,
        uint32_t application, uint32_t engine, uint32_t headroom, kernarium_runtime_gpu_budget *plan) {
    if (!memoryMiB || !processors || application != 61 || engine != 67 || headroom != 71 ||
        !plan || plan->struct_size != sizeof(*plan)) return -EINVAL;
    plan->short_of_floor = 0;
    return 0;
}

int kernarium_runtime_loader_run(MTKView *view, const kernarium_runtime_boot *boot) {
    if (NSThread.isMainThread || !view || !boot || boot->struct_size != sizeof(*boot) ||
        !boot->width || !boot->height || boot->use_jit != KERNARIUM_RUNTIME_ENGINE_GADGETS ||
        boot->android_boot_mode != KERNARIUM_RUNTIME_ANDROID_BOOT_NORMAL || boot->android_root != 0 ||
        boot->android_aot_disabled != 1 || boot->android_camera_mode != KERNARIUM_RUNTIME_ANDROID_CAMERA_BLOCKED ||
        boot->gpu_budget_application_mib != 61 || boot->gpu_budget_engine_mib != 67 ||
        boot->gpu_budget_headroom_mib != 71 || !boot->android_release_path || !boot->android_data_disk_path) return -EINVAL;
    NSString *release = [[NSString stringWithUTF8String:boot->android_release_path] stringByResolvingSymlinksInPath];
    NSString *disk = [[NSString stringWithUTF8String:boot->android_data_disk_path] stringByResolvingSymlinksInPath];
    NSURL *marker = [NSURL fileURLWithPath:[release stringByAppendingPathComponent:@"sentinel.txt"]];
    if (![release isEqualToString:expectedReleasePath] || ![disk isEqualToString:expectedDiskPath] ||
        ![[NSString stringWithContentsOfURL:marker encoding:NSUTF8StringEncoding error:nil] isEqualToString:releaseText] ||
        ![diskText writeToFile:disk atomically:YES encoding:NSUTF8StringEncoding error:nil]) return -EIO;
    NSDictionary *readback = ONFAndariumMetalReadback(fixtureMetalDevice);
    std::unique_lock<std::mutex> guard(fixtureLock);
    fixtureMetalReadback = readback;
    if (readback[@"error"] || ![readback[@"words_matched"] isEqual:readback[@"words_expected"]]) {
        fixtureError = readback[@"error"] ?: @"Metal compute readback differed from the expected values";
        return -EIO;
    }
    fixtureRunning = true;
    [fixtureEvents addObject:@"run"];
    dispatch_async(dispatch_get_main_queue(), ^{
        fixtureView = view;
        fixtureRenderer = [AndariumFixtureRenderer new];
        fixtureRenderer.queue = [view.device newCommandQueue];
        view.paused = YES;
        view.enableSetNeedsDisplay = NO;
        view.colorPixelFormat = MTLPixelFormatBGRA8Unorm;
        CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
        if (space) {
            ((CAMetalLayer *)view.layer).colorspace = space;
            CGColorSpaceRelease(space);
        }
        view.delegate = fixtureRenderer;
        [fixtureRenderer tryDraw:view frame:1 attempts:20];
    });
    const bool stopped = fixtureStopped.wait_for(guard, std::chrono::seconds(120), [] {
        return fixtureStop && fixtureSynced;
    });
    fixtureRunning = false;
    guard.unlock();
    {
        std::lock_guard<std::mutex> resultGuard(fixtureLock);
        [fixtureEvents addObject:stopped ? @"run-return" : @"run-timeout"];
    }
    return stopped ? stoppedStatus : -ETIMEDOUT;
}

int kernarium_runtime_loader_read_statistics(kernarium_runtime_statistics *stats) {
    if (!stats || stats->struct_size != sizeof(*stats)) return -EINVAL;
    std::lock_guard<std::mutex> guard(fixtureLock);
    if (!fixtureRunning) return -ENODEV;
    stats->processor_count = 1;
    stats->display_active = 1;
    stats->presented_frames = fixtureFrames;
    return 0;
}

int kernarium_runtime_loader_sync(kernarium_runtime_settle *settle) {
    std::lock_guard<std::mutex> guard(fixtureLock);
    if (!fixtureRunning || !settle || settle->struct_size != sizeof(*settle)) return -EINVAL;
    settle->guest_storage = KERNARIUM_RUNTIME_GUEST_STORAGE_CONFIRMED;
    fixtureSynced = true;
    [fixtureEvents addObject:@"sync"];
    return 0;
}

void kernarium_runtime_loader_request_stop(void) {
    std::lock_guard<std::mutex> guard(fixtureLock);
    if (!fixtureRunning || fixtureStop) return;
    [fixtureEvents addObject:@"stop"];
    fixtureStop = true;
    fixtureStopped.notify_one();
}

void kernarium_runtime_loader_send_touch(uint32_t slot, uint32_t x, uint32_t y, int pressed) {
    std::lock_guard<std::mutex> guard(fixtureLock);
    [fixtureEvents addObject:[NSString stringWithFormat:@"touch:%u:%u:%u:%d", slot, x, y, pressed]];
    if (slot == 0 && !pressed) {
        dispatch_async(dispatch_get_main_queue(), ^{
            [fixtureRenderer tryDraw:fixtureView frame:2 attempts:20];
        });
    }
}

void kernarium_runtime_loader_cancel_touch(uint32_t slot) {
    std::lock_guard<std::mutex> guard(fixtureLock);
    [fixtureEvents addObject:[NSString stringWithFormat:@"cancel:%u", slot]];
}

void kernarium_runtime_loader_send_key(uint16_t code, int pressed) {
    std::lock_guard<std::mutex> guard(fixtureLock);
    [fixtureEvents addObject:@"unexpected-key"];
}

int kernarium_runtime_loader_quiesce_resident(kernarium_runtime_settle *settle) {
    std::lock_guard<std::mutex> guard(fixtureLock);
    [fixtureEvents addObject:@"unexpected-quiesce"];
    return -ENOTSUP;
}

void kernarium_runtime_loader_resume(void) {
    std::lock_guard<std::mutex> guard(fixtureLock);
    [fixtureEvents addObject:@"unexpected-resume"];
}

@interface AndariumFixtureController : UIViewController
- (void)start;
- (void)advance;
- (void)didStop:(NSError *)error;
@end

@implementation AndariumFixtureController {
    id<ONFGuestRuntimeBackend> _runtime;
    id<MTLDevice> _device;
    UIView *_renderer;
    NSURL *_documents;
    NSURL *_release;
    NSURL *_disk;
    NSString *_token;
    NSMutableArray<NSNumber *> *_states;
    NSUInteger _phase;
    NSUInteger _callbacks;
    NSDictionary *_batterySnapshot;
    BOOL _productionRejected;
    BOOL _pendingCancelVerified;
    BOOL _concurrentStartRejected;
    BOOL _fixtureLaunchStarted;
    BOOL _terminal;
}

- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if (!_fixtureLaunchStarted) {
        _fixtureLaunchStarted = YES;
        [self start];
    }
}

- (void)writePhase:(NSString *)phase extra:(NSDictionary *)extra {
    NSMutableDictionary *result = [@{
        @"schema": @1, @"test": @"authored-andarium-loader-ios27-simulator", @"phase": phase,
        @"nonce": _token ?: @"", @"physical_device": @NO,
        @"android_boot_verified": @NO, @"apple_guest_boot_verified": @NO,
    } mutableCopy];
    if (extra) [result addEntriesFromDictionary:extra];
    NSData *data = [NSJSONSerialization dataWithJSONObject:result options:0 error:nil];
    [data writeToURL:[_documents URLByAppendingPathComponent:stateFile] atomically:YES];
}

- (void)fail:(NSString *)reason {
    if (_terminal) return;
    _terminal = YES;
    [self writePhase:@"failed" extra:@{@"reason": reason, @"states": _states ?: @[]}];
    [_runtime shutdown];
}

- (void)mount:(UIView *)view {
    CGRect bounds = self.view.bounds;
    CGFloat width = MIN(bounds.size.width, bounds.size.height * 720.0 / 1280.0);
    CGFloat height = width * 1280.0 / 720.0;
    view.frame = CGRectMake(CGRectGetMidX(bounds) - width / 2, CGRectGetMidY(bounds) - height / 2, width, height);
    [self.view addSubview:view];
    [view layoutIfNeeded];
}

- (void)start {
    // The parent launcher passes exactly one per-run nonce and externally steps the
    // two screenshot phases. No system firmware, framework or network is involved.
    _token = NSProcessInfo.processInfo.environment[@"ONF_ANDARIUM_FIXTURE_NONCE"] ?: @"";
    NSFileManager *files = NSFileManager.defaultManager;
    _documents = [files URLForDirectory:NSDocumentDirectory inDomain:NSUserDomainMask
                    appropriateForURL:nil create:YES error:nil];
    _states = [NSMutableArray array];
    NSError *error = nil;
    _productionRejected = ONFMakeEmbeddedAndariumRuntimeForValidation(&error) == nil &&
                          [error.domain isEqualToString:@"OldNewFirmware.Andarium"] && error.code == 5;
    _device = MTLCreateSystemDefaultDevice();
    if (!_productionRejected || !_device || ![[NSUUID alloc] initWithUUIDString:_token] ||
        NSProcessInfo.processInfo.operatingSystemVersion.majorVersion != 27) {
        [self fail:@"Wrong platform, missing Metal, or production factory unexpectedly admitted Simulator"];
        return;
    }
    _batterySnapshot = ONFAndariumBatterySimulatorSnapshot(UIDevice.currentDevice);
    fixtureMetalDevice = _device;
    if (!ONFHostRuntimeStatusFixture()) {
        [self fail:@"JIT error, engine-exit and live-panel status contracts failed"];
        return;
    }
    _release = [NSBundle.mainBundle.resourceURL URLByAppendingPathComponent:@"AuthoredRelease" isDirectory:YES];
    NSURL *support = [files URLForDirectory:NSApplicationSupportDirectory inDomain:NSUserDomainMask
                           appropriateForURL:nil create:YES error:&error];
    NSURL *directory = [[support URLByAppendingPathComponent:@"AndariumFixture" isDirectory:YES]
                         URLByAppendingPathComponent:_token isDirectory:YES];
    if (!directory || ![files createDirectoryAtURL:directory withIntermediateDirectories:YES attributes:nil error:&error]) {
        [self fail:@"Cannot create the fixture's isolated data directory"];
        return;
    }
    _disk = [directory URLByAppendingPathComponent:@"authored.data" isDirectory:NO];
    expectedReleasePath = _release.path.stringByResolvingSymlinksInPath;
    expectedDiskPath = _disk.path.stringByResolvingSymlinksInPath;
    fixtureEvents = [NSMutableArray array];
    if ([files fileExistsAtPath:_disk.path]) { [self fail:@"Fixture data file already exists"]; return; }

    id<ONFGuestRuntimeBackend> cancelled = ONFMakeAndariumSimulatorFixture(_device, _release, _disk);
    __block NSUInteger cancelCalls = 0;
    __block ONFGuestRuntimeState cancelResult = ONFGuestRuntimeStateCreated;
    cancelled.stateChanged = ^(ONFGuestRuntimeState state) { cancelResult = state; };
    cancelled.stopped = ^(NSError *failure) { if (!failure) ++cancelCalls; };
    _pendingCancelVerified = [cancelled cancelPendingStart] && ![cancelled cancelPendingStart] &&
                             cancelCalls == 1 && cancelResult == ONFGuestRuntimeStateExited && !fixtureEvents.count;
    if (!_pendingCancelVerified) { [self fail:@"An unmounted adapter did not cancel cleanly"]; return; }

    _runtime = ONFMakeAndariumSimulatorFixture(_device, _release, _disk);
    _renderer = [_runtime nativeDisplayView];
    if (![_renderer isKindOfClass:MTKView.class]) { [self fail:@"Expected the adapter's native Metal view"]; return; }
    __weak typeof(self) weakSelf = self;
    _runtime.stateChanged = ^(ONFGuestRuntimeState state) {
        AndariumFixtureController *self = weakSelf;
        if (!self) return;
        if (!NSThread.isMainThread) return;
        [self->_states addObject:@(state)];
    };
    _runtime.stopped = ^(NSError *failure) {
        AndariumFixtureController *self = weakSelf;
        if (self) [self didStop:failure];
    };
    [self mount:_renderer];
    [self.view layoutIfNeeded];
    if (_renderer.window != self.view.window) { [self fail:@"Native view did not join the fixture window"]; return; }
    // The initial sample starts the worker; a repeated layout must not start a second guest.
    [_runtime nativeDisplayViewDidLayout:_renderer];
    [_runtime nativeDisplayViewDidLayout:_renderer];
    [self advance];
}

- (NSString *)command {
    NSData *raw = [NSData dataWithContentsOfURL:[_documents URLByAppendingPathComponent:commandFile]];
    if (!raw) return nil;
    NSDictionary *data = [NSJSONSerialization JSONObjectWithData:raw options:0 error:nil];
    if (![data isKindOfClass:NSDictionary.class] || ![data[@"nonce"] isEqual:_token]) return nil;
    NSString *operation = data[@"operation"];
    return [operation isKindOfClass:NSString.class] ? operation : nil;
}

- (void)advance {
    if (_terminal) return;
    NSString *rendererError;
    uint64_t frames;
    {
        std::lock_guard<std::mutex> guard(fixtureLock);
        rendererError = fixtureError;
        frames = fixtureFrames;
    }
    if (rendererError) { [self fail:rendererError]; return; }
    if (_phase == 0 && frames == 1 && _runtime.isReady) {
        id<ONFGuestRuntimeBackend> other = ONFMakeAndariumSimulatorFixture(_device, _release, _disk);
        UIView *otherView = [other nativeDisplayView];
        __block NSUInteger refusal = 0;
        other.stopped = ^(NSError *error) {
            if ([error.domain isEqualToString:@"OldNewFirmware.Andarium"] && error.code == 1) ++refusal;
        };
        // Mount without covering the real raster; the process claim rejects it synchronously.
        otherView.frame = CGRectMake(0, 0, 2, 2);
        [self.view addSubview:otherView];
        [other nativeDisplayViewDidLayout:otherView];
        [otherView removeFromSuperview];
        _concurrentStartRejected = refusal == 1;
        if (!_concurrentStartRejected) { [self fail:@"A competing start was admitted"]; return; }
        _phase = 1;
        [self writePhase:@"first-frame" extra:nil];
    } else if (_phase == 1 && [[self command] isEqualToString:@"touch"]) {
        if ([_runtime touchSlot:0 action:ONFGuestTouchActionMove normalizedX:0.5 normalizedY:0.5] ||
            [_runtime touchSlot:0 action:ONFGuestTouchActionBegin normalizedX:std::numeric_limits<double>::quiet_NaN() normalizedY:0.5] ||
            [_runtime touchSlot:(unsigned)_runtime.maximumContacts action:ONFGuestTouchActionBegin normalizedX:0.5 normalizedY:0.5] ||
            ![_runtime touchSlot:0 action:ONFGuestTouchActionBegin normalizedX:0.25 normalizedY:0.75] ||
            ![_runtime touchSlot:0 action:ONFGuestTouchActionMove normalizedX:0.5 normalizedY:0.5] ||
            ![_runtime touchSlot:0 action:ONFGuestTouchActionEnd normalizedX:0.75 normalizedY:0.25] ||
            ![_runtime touchSlot:1 action:ONFGuestTouchActionBegin normalizedX:0.5 normalizedY:0.5]) {
            [self fail:@"The adapter did not enforce the normalized touch contract"];
            return;
        }
        _phase = 2;
    } else if (_phase == 2 && frames == 2) {
        _phase = 3;
        [self writePhase:@"touch-frame" extra:nil];
    } else if (_phase == 3 && [[self command] isEqualToString:@"stop"]) {
        if (![_runtime touchSlot:1 action:ONFGuestTouchActionCancel normalizedX:0 normalizedY:0]) {
            [self fail:@"An active adapter contact did not cancel"];
            return;
        }
        _phase = 4;
        if (![_runtime shutdown] || _runtime.isReady || [_runtime shutdown] ||
            [_runtime touchSlot:0 action:ONFGuestTouchActionBegin normalizedX:0.5 normalizedY:0.5]) {
            [self fail:@"Stop did not reject repeat requests and subsequent input"];
            return;
        }
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 50 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ [self advance]; });
}

- (void)didStop:(NSError *)error {
    if (_terminal) return;
    if (!NSThread.isMainThread || _phase != 4 || ++_callbacks != 1 || error.code != stoppedStatus ||
        ![error.domain isEqualToString:@"OldNewFirmware.Andarium"] || _renderer.window != self.view.window) {
        NSString *rendererError;
        {
            std::lock_guard<std::mutex> guard(fixtureLock);
            rendererError = fixtureError;
        }
        [self fail:rendererError ?: error.localizedDescription ?: @"Unexpected stop callback or early view teardown"];
        return;
    }
    NSArray<NSString *> *events;
    NSDictionary *metalReadback;
    {
        std::lock_guard<std::mutex> guard(fixtureLock);
        events = [fixtureEvents copy];
        metalReadback = fixtureMetalReadback;
    }
    fixtureView.delegate = nil;
    fixtureRenderer = nil;
    fixtureView = nil;
    [_renderer removeFromSuperview];
    id<ONFGuestRuntimeBackend> retry = ONFMakeAndariumSimulatorFixture(_device, _release, _disk);
    UIView *retryView = [retry nativeDisplayView];
    __block NSUInteger refusal = 0;
    retry.stopped = ^(NSError *failure) {
        if ([failure.domain isEqualToString:@"OldNewFirmware.Andarium"] && failure.code == 10) ++refusal;
    };
    [self mount:retryView];
    [self.view layoutIfNeeded];
    if (retryView.window == self.view.window) [retry nativeDisplayViewDidLayout:retryView];
    [retryView removeFromSuperview];
    NSString *data = [NSString stringWithContentsOfURL:_disk encoding:NSUTF8StringEncoding error:nil];
    NSString *marker = [NSString stringWithContentsOfURL:[_release URLByAppendingPathComponent:@"sentinel.txt"]
                                                encoding:NSUTF8StringEncoding error:nil];
    _terminal = YES;
    [self writePhase:@"completed" extra:@{
        @"states": _states, @"events": events, @"production_factory_refused_simulator": @(_productionRejected),
        @"cancelled_before_start": @(_pendingCancelVerified), @"overlap_rejected": @(_concurrentStartRejected),
        @"forced_stop_status": @(error.code), @"stop_callbacks": @(_callbacks),
        @"view_detached_after_stop": @(_renderer.superview == nil), @"restart_rejected_after_failure": @(refusal == 1),
        @"isolated_data_written": @([data isEqualToString:diskText]), @"bundle_sentinel_preserved": @([marker isEqualToString:releaseText]),
        @"battery": _batterySnapshot ?: @{}, @"metal_readback": metalReadback ?: @{},
        @"host_status_contract_passed": @YES,
    }];
}
@end

@interface AndariumFixtureScene : UIResponder <UIWindowSceneDelegate>
@property(nonatomic, strong) UIWindow *window;
@end

@implementation AndariumFixtureScene
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session
      options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [AndariumFixtureController new];
    self.window.rootViewController.view.backgroundColor = UIColor.blackColor;
    [self.window makeKeyAndVisible];
}
@end

@interface AndariumFixtureApp : UIResponder <UIApplicationDelegate>
@end
@implementation AndariumFixtureApp
@end

int main(int argc, char *argv[]) {
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(AndariumFixtureApp.class));
    }
}
