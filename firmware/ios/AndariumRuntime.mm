// SPDX-License-Identifier: GPL-2.0-or-later
#import "AndariumRuntime.h"
#import "KernariumRuntimeLoader.h"
#import <MetalKit/MetalKit.h>
#import <TargetConditionals.h>
#import <UIKit/UIKit.h>
#include <atomic>
#include <cmath>

#if defined(ONF_ANDARIUM_SIMULATOR_FIXTURE) && !TARGET_OS_SIMULATOR
#error The authored Andarium fixture is restricted to the iOS Simulator
#endif

namespace {
constexpr uint32_t guestWidth = 720;
constexpr uint32_t guestHeight = 1280;
// iDroid's own XR setup marks 4 GiB as experimental; this is the first
// realistic Android substrate size without pretending iDroid is validated.
constexpr uint32_t guestMemoryMiB = 4096;
constexpr uint32_t guestProcessors = 2;
// iDroid documents a 30-GiB fresh install and a 21.75-GiB existing local
// image. Sparse disk allocation lets Android grow only as data is written.
constexpr uint32_t guestDataGiB = 32;
constexpr uint16_t androidHomeKey = 172;

NSError *AndariumError(NSInteger code, NSString *message) {
    return [NSError errorWithDomain:@"OldNewFirmware.Andarium" code:code
                           userInfo:@{NSLocalizedDescriptionKey: message}];
}
}

@interface ONFAndariumRuntime : NSObject <ONFGuestRuntimeBackend>
- (instancetype)initWithDevice:(id<MTLDevice>)device release:(NSURL *)release disk:(NSURL *)disk;
- (BOOL)live;
- (void)cancelAllTouches;
- (nullable NSError *)runOnWorker;
- (void)scheduleControlTick;
@end

// The upstream loader selects one framework per process and its input and
// lifecycle calls address a process-global guest. Keep the claim until the run
// and all queued control work have returned. Main queue only.
static ONFAndariumRuntime *ActiveAndarium;
static BOOL AndariumRequiresReopen;

@implementation ONFAndariumRuntime {
    MTKView *_display;
    NSURL *_release;
    NSURL *_disk;
    dispatch_queue_t _controls;
    ONFGuestRuntimeState _state;
    NSUInteger _contacts;
    uint32_t _bootIndex;
    uint64_t _lastPresented;
    // Main-queue request state, separate from work on the control queue.
    BOOL _pauseRequested;
    NSUInteger _pendingResumes;
    BOOL _stopRequested;
    BOOL _ready;
    BOOL _workerRequiresReopen;
    std::atomic_bool _skipRun;
    std::atomic_bool _runReturned;
    // Accessed only by the serial control queue.
    BOOL _attemptedStopSync;
}

@synthesize stateChanged = _stateChanged, stopped = _stopped;

- (instancetype)initWithDevice:(id<MTLDevice>)device release:(NSURL *)release disk:(NSURL *)disk {
    if ((self = [super init])) {
        _display = [[MTKView alloc] initWithFrame:CGRectZero device:device];
        _display.userInteractionEnabled = NO;
        _display.autoResizeDrawable = NO;
        _display.drawableSize = CGSizeMake(guestWidth, guestHeight);
        _display.backgroundColor = UIColor.blackColor;
        _release = release;
        _disk = disk;
        _state = ONFGuestRuntimeStateCreated;
        _skipRun.store(false);
        _runReturned.store(false);
        _controls = dispatch_queue_create("org.oldnewios.andarium.control", DISPATCH_QUEUE_SERIAL);
    }
    return self;
}

- (NSInteger)maximumContacts { return KERNARIUM_RUNTIME_TOUCH_CONTACTS; }
- (UIView *)nativeDisplayView { return _display; }
- (CGSize)nativeGuestDisplaySize { return CGSizeMake(guestWidth, guestHeight); }
- (BOOL)isExecutionPrepared { return _state == ONFGuestRuntimeStateRunning && [self live]; }
- (BOOL)isReady { return _ready && !_pauseRequested && _pendingResumes == 0 && !_stopRequested && [self live]; }
- (BOOL)isRunning { return _state == ONFGuestRuntimeStateRunning && [self live]; }
- (BOOL)live { return ActiveAndarium == self && !_runReturned.load(); }

- (void)publish:(ONFGuestRuntimeState)state {
    if (_state == state) return;
    _state = state;
    if (self.stateChanged) self.stateChanged(state);
}

- (void)finish:(NSError *)error {
    _ready = NO;
    _contacts = 0;
    if (ActiveAndarium == self) ActiveAndarium = nil;
    [self publish:error ? ONFGuestRuntimeStateFailed : ONFGuestRuntimeStateExited];
    if (self.stopped) self.stopped(error);
}

- (void)nativeDisplayViewDidLayout:(UIView *)view {
    if (_state != ONFGuestRuntimeStateCreated || view != _display || !view.window ||
        CGRectIsEmpty(view.bounds)) return;
    if (AndariumRequiresReopen) {
        [self finish:AndariumError(10, @"上次运行未确认正常退出。请重新打开验证宿主，数据盘已保留。")];
        return;
    }
    if (ActiveAndarium) {
        [self finish:AndariumError(1, @"另一个 Android 验证会话仍在运行或退出中。")];
        return;
    }
    ActiveAndarium = self;
    [self publish:ONFGuestRuntimeStateLoaded];
    [NSThread detachNewThreadWithBlock:^{ @autoreleasepool {
        NSThread.currentThread.name = @"andarium-runtime";
        NSError *error = [self runOnWorker];
        self->_runReturned.store(true);
        // Wait for input/statistics/stop/suspend work to drain before another
        // instance can pass the process-global claim.
        dispatch_async(self->_controls, ^{
            dispatch_async(dispatch_get_main_queue(), ^{
                if (self->_workerRequiresReopen) AndariumRequiresReopen = YES;
                [self finish:error];
            });
        });
    }}];
    [self scheduleControlTick];
}

- (NSError *)runOnWorker {
    if (_skipRun.load()) return nil;
    if (kernarium_runtime_loader_select(KERNARIUM_RUNTIME_GUEST_ANDROID) != 0) {
        _workerRequiresReopen = YES;
        return AndariumError(2, @"无法加载内置的 Android 运行时或其 API 不匹配。");
    }
    if (!kernarium_runtime_loader_guest_memory_admitted(guestMemoryMiB))
        return AndariumError(3, @"宿主当前的地址空间不足以启动 Android 验证会话。");
    const auto budget = kernarium_runtime_loader_launch_memory_set();
    kernarium_runtime_gpu_budget plan = {};
    plan.struct_size = sizeof(plan);
    if (kernarium_runtime_loader_plan_gpu_budget(guestMemoryMiB, guestProcessors,
            budget.application_mib, budget.engine_mib, budget.headroom_mib, &plan) != 0 ||
        plan.short_of_floor)
        return AndariumError(4, @"宿主可用内存不足以同时容纳 Android 和 GPU。");
    if (_skipRun.load()) return nil;

    const char *diskPath = _disk.fileSystemRepresentation;
    const char *releasePath = _release.fileSystemRepresentation;
    if (!diskPath || !releasePath) return AndariumError(9, @"Android 启动文件路径不可读。");
    kernarium_runtime_boot request = {};
    request.struct_size = sizeof(request);
    request.width = guestWidth;
    request.height = guestHeight;
    request.dots_per_inch = 320;
    request.guest_memory_mib = guestMemoryMiB;
    request.guest_processor_count = guestProcessors;
    request.android_boot_mode = KERNARIUM_RUNTIME_ANDROID_BOOT_NORMAL;
    request.android_data_disk_path = diskPath;
    request.android_release_path = releasePath;
    request.android_data_gib = guestDataGiB;
    request.gpu_budget_application_mib = budget.application_mib;
    request.gpu_budget_engine_mib = budget.engine_mib;
    request.gpu_budget_headroom_mib = budget.headroom_mib;
    request.use_jit = KERNARIUM_RUNTIME_ENGINE_GADGETS;
    request.android_aot_disabled = 1;
    request.android_camera_mode = KERNARIUM_RUNTIME_ANDROID_CAMERA_BLOCKED;
    const int status = kernarium_runtime_loader_run(_display, &request);
    // Upstream returns 0 for an Android-confirmed clean power-off. A forced
    // host stop can be nonzero; do not report all requested stops as clean.
    _workerRequiresReopen = status != 0;
    return status == 0 ? nil : AndariumError(status, [NSString stringWithFormat:
        @"内置 Android 运行时退出（%d）。未确认客体正常关机。", status]);
}

- (void)scheduleControlTick {
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 250 * NSEC_PER_MSEC),
                   dispatch_get_main_queue(), ^{
        if (![self live]) return;
        const BOOL stopping = self->_stopRequested;
        dispatch_async(self->_controls, ^{
            if (self->_runReturned.load()) return;
            kernarium_runtime_statistics stats = {};
            stats.struct_size = sizeof(stats);
            const BOOL executing = kernarium_runtime_loader_read_statistics(&stats) == 0 &&
                                   stats.processor_count != 0;
            if (stopping) {
                if (executing && !self->_attemptedStopSync) {
                    kernarium_runtime_settle settle = {};
                    settle.struct_size = sizeof(settle);
                    const int dirty = kernarium_runtime_loader_sync(&settle);
                    self->_attemptedStopSync = settle.guest_storage != KERNARIUM_RUNTIME_GUEST_STORAGE_NO_GUEST &&
                                               settle.guest_storage != KERNARIUM_RUNTIME_GUEST_STORAGE_NOT_REPORTED;
                    if (dirty != 0 || settle.guest_storage != KERNARIUM_RUNTIME_GUEST_STORAGE_CONFIRMED)
                        NSLog(@"Andarium Android storage writeback not confirmed (host=%d guest=%u)",
                              dirty, settle.guest_storage);
                }
                // A stop can race the start of run(), where an upstream idle
                // stop is lost. Retry until the worker has really returned.
                if (!self->_runReturned.load()) kernarium_runtime_loader_request_stop();
            }
            dispatch_async(dispatch_get_main_queue(), ^{
                if (![self live]) return;
                if (executing && !self->_stopRequested) {
                    const BOOL restarted = stats.boot_index != self->_bootIndex;
                    if (restarted || stats.display_active != 1) {
                        self->_bootIndex = stats.boot_index;
                        self->_ready = NO;
                        [self cancelAllTouches];
                    }
                    // This is an input scheduling gate only. A present can be
                    // a boot animation (and the count survives guest restart).
                    if (!restarted && stats.presented_frames > self->_lastPresented && stats.display_active == 1)
                        self->_ready = YES;
                    self->_lastPresented = stats.presented_frames;
                    [self publish:ONFGuestRuntimeStateRunning];
                } else if (!executing) {
                    self->_ready = NO;
                    [self cancelAllTouches];
                }
                [self scheduleControlTick];
            });
        });
    });
}

- (BOOL)displayInfoWidth:(uint32_t *)width height:(uint32_t *)height
                  stride:(uint32_t *)stride serial:(uint32_t *)serial { return NO; }
- (int)copyFrameInto:(void *)destination capacity:(size_t)capacity
                width:(uint32_t *)width height:(uint32_t *)height
               stride:(uint32_t *)stride serial:(uint32_t *)serial { return -1; }

- (BOOL)touchSlot:(unsigned)slot action:(ONFGuestTouchAction)action
      normalizedX:(double)x normalizedY:(double)y {
    if (slot >= KERNARIUM_RUNTIME_TOUCH_CONTACTS || ![self live]) return NO;
    const NSUInteger bit = NSUInteger(1) << slot;
    if (action == ONFGuestTouchActionCancel) {
        if (!(_contacts & bit)) return NO;
        kernarium_runtime_loader_cancel_touch(slot);
        _contacts &= ~bit;
        return YES;
    }
    if (![self isReady] || !std::isfinite(x) || !std::isfinite(y) ||
        x < 0 || x > 1 || y < 0 || y > 1) return NO;
    if (action == ONFGuestTouchActionBegin) {
        if (_contacts & bit) return NO;
        _contacts |= bit;
    } else if ((action != ONFGuestTouchActionMove && action != ONFGuestTouchActionEnd) ||
               !(_contacts & bit)) {
        return NO;
    }
    kernarium_runtime_loader_send_touch(slot, std::lround(x * KERNARIUM_RUNTIME_TOUCH_MAXIMUM),
        std::lround(y * KERNARIUM_RUNTIME_TOUCH_MAXIMUM), action != ONFGuestTouchActionEnd);
    if (action == ONFGuestTouchActionEnd) _contacts &= ~bit;
    return YES;
}

- (void)cancelAllTouches {
    for (unsigned slot = 0; _contacts && slot < KERNARIUM_RUNTIME_TOUCH_CONTACTS; ++slot)
        [self touchSlot:slot action:ONFGuestTouchActionCancel normalizedX:0 normalizedY:0];
}

- (BOOL)tabletAction:(ONFGuestTabletAction)action normalizedX:(double)x normalizedY:(double)y { return NO; }
- (BOOL)home {
    if (![self isReady]) return NO;
    kernarium_runtime_loader_send_key(androidHomeKey, 1);
    kernarium_runtime_loader_send_key(androidHomeKey, 0);
    return YES;
}

- (BOOL)pause {
    if (![self isRunning] || _stopRequested || _pauseRequested) return NO;
    [self cancelAllTouches];
    _pauseRequested = YES;
    dispatch_async(_controls, ^{
        if (self->_runReturned.load()) return;
        // Control requests are async; acceptance does not confirm suspension.
        kernarium_runtime_settle settle = {};
        settle.struct_size = sizeof(settle);
        const int dirty = kernarium_runtime_loader_quiesce_resident(&settle);
        if (dirty != 0 || settle.guest_suspension != KERNARIUM_RUNTIME_GUEST_SUSPENSION_SUSPENDED)
            NSLog(@"Andarium Android suspend not confirmed (host=%d guest=%u)", dirty, settle.guest_suspension);
    });
    return YES;
}

- (BOOL)resume {
    if (![self live] || _stopRequested || !_pauseRequested) return NO;
    // A subsequent pause must be accepted immediately and run after this
    // resume. Keep input gated until the last accepted resume has returned.
    _pauseRequested = NO;
    ++_pendingResumes;
    dispatch_async(_controls, ^{
        if (self->_runReturned.load()) return;
        kernarium_runtime_loader_resume();
        dispatch_async(dispatch_get_main_queue(), ^{
            if ([self live]) --self->_pendingResumes;
        });
    });
    return YES;
}

- (BOOL)cancelPendingStart {
    if (_state == ONFGuestRuntimeStateCreated) { [self finish:nil]; return YES; }
    if (_state != ONFGuestRuntimeStateLoaded) return NO;
    return [self shutdown];
}

- (BOOL)shutdown {
    // This prototype's host Stop control. Android's normal power-off remains
    // available from its own UI; the stopped callback carries the distinction.
    if (![self live] || _stopRequested) return NO;
    [self cancelAllTouches];
    _stopRequested = YES;
    _skipRun.store(true);
    return YES;
}
@end

id<ONFGuestRuntimeBackend> ONFMakeEmbeddedAndariumRuntimeForValidation(NSError **error) {
#if TARGET_OS_IOS && !TARGET_OS_SIMULATOR && !TARGET_OS_MACCATALYST
    NSError *failure = nil;
    if (!NSThread.isMainThread) {
        failure = AndariumError(5, @"内置 Android 验证要求在 iOS 真机的主线程创建会话。");
    } else {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        NSBundle *bundle = NSBundle.mainBundle;
        NSURL *release = [bundle.resourceURL URLByAppendingPathComponent:@"andarium-system" isDirectory:YES];
        NSURL *framework = [bundle.privateFrameworksURL URLByAppendingPathComponent:
                            @"KRuntime_Android_6_18_4K.framework" isDirectory:YES];
        NSFileManager *files = NSFileManager.defaultManager;
        if (!device || ![device supportsFamily:MTLGPUFamilyMetal4]) {
            failure = AndariumError(6, @"内置 Android 验证需要支持 Metal 4 的设备。");
        } else if (!framework || !release || ![files fileExistsAtPath:framework.path] ||
                   ![files fileExistsAtPath:[release URLByAppendingPathComponent:@"release-manifest.json"].path]) {
            failure = AndariumError(7, @"当前应用没有内置匹配的 Android 框架和系统镜像。");
        } else if (kernarium_runtime_loader_memory_entitlements().increased_memory_limit !=
                   KERNARIUM_ENTITLEMENT_STATUS_PRESENT) {
            failure = AndariumError(8, @"当前签名或宿主没有实际启用 Increased Memory Limit。");
        } else {
            NSURL *support = [files URLForDirectory:NSApplicationSupportDirectory inDomain:NSUserDomainMask
                                   appropriateForURL:nil create:YES error:&failure];
            NSURL *data = [support URLByAppendingPathComponent:@"AndariumValidation" isDirectory:YES];
            if (data && [files createDirectoryAtURL:data withIntermediateDirectories:YES attributes:nil error:&failure]) {
                NSURL *disk = [data URLByAppendingPathComponent:@"data.img" isDirectory:NO];
                return [[ONFAndariumRuntime alloc] initWithDevice:device release:release disk:disk];
            }
        }
    }
    if (error) *error = failure;
#else
    // The Simulator SDK does not declare MTLGPUFamilyMetal4. Keep the entire
    // production capability check and loader setup in the phone-only build.
    if (error) *error = AndariumError(5, @"内置 Android 验证要求在 iOS 真机的主线程创建会话。");
#endif
    return nil;
}

#if defined(ONF_ANDARIUM_SIMULATOR_FIXTURE)
// Only the separate Simulator target links an authored loader in place of the
// upstream loader. It still exercises this adapter's view, worker and controls.
extern "C" id<ONFGuestRuntimeBackend>
ONFMakeAndariumSimulatorFixture(id<MTLDevice> device, NSURL *release, NSURL *disk) {
    if (!NSThread.isMainThread || !device || !release.isFileURL || !disk.isFileURL) return nil;
    return [[ONFAndariumRuntime alloc] initWithDevice:device release:release disk:disk];
}
#endif
