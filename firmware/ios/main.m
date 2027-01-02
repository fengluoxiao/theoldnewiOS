// Host controls only. The displayed system UI comes from the guest backend.
// GPL-2.0-or-later
#import <UIKit/UIKit.h>
#import <QuartzCore/QuartzCore.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#import <pthread.h>
#import <pthread/qos.h>
#import <sys/qos.h>
#import <sys/stat.h>
#import <unistd.h>
#import <stdlib.h>
#import <string.h>
#import <limits.h>
#import <math.h>
#import <CommonCrypto/CommonDigest.h>
#import <zlib.h>
#import <stdatomic.h>
#import <objc/runtime.h>
#import "FramePool.h"
#import "HostRuntimeStatus.h"
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
#import "KernariumLinuxRuntime.h"
#import "IDroidmonyRuntime.h"
#endif
#import "qemu-ios-ui.h"
#import "qemu-macos-extras.h"
#import "StikDebugHandshake.inc"

extern int onios_interpreter(void);
extern unsigned onios_codec_mask(void);
extern int onios_run(int, char **);
extern bool onios_copy_frame(void *, size_t, int *, int *, uint64_t *);
extern bool onios_frame_changed(uint64_t);
extern void onios_report_progress(uint64_t);
extern int onios_power_on(void);
extern int onios_power_on_status(void);
extern void onios_set_host_foreground(bool);
static atomic_uint_fast64_t PresentedSerial;
// Both embedded engines and on-device preparation share the host process.
// Once QEMU starts, only a retained ARM32 machine may be powered on again.
static atomic_bool FirmwareEngineClaimed;

@interface ONFCacheRepairCancellation : NSObject {
@public
    atomic_bool cancelled;
}
@end

@implementation ONFCacheRepairCancellation
- (instancetype)init {
    if ((self = [super init])) atomic_init(&cancelled, false);
    return self;
}
@end

static NSString * const VMError = @"OldNewFirmware";

static NSURL *Library(void) {
    NSURL *documents = [[NSFileManager defaultManager] URLsForDirectory:NSDocumentDirectory
                                                            inDomains:NSUserDomainMask].firstObject;
    NSURL *root = [documents URLByAppendingPathComponent:@"Firmware" isDirectory:YES];
    [[NSFileManager defaultManager] createDirectoryAtURL:root withIntermediateDirectories:YES attributes:nil error:nil];
    return root;
}

static NSError *Failure(NSString *reason) {
    return [NSError errorWithDomain:VMError code:1 userInfo:@{NSLocalizedDescriptionKey: reason}];
}

#import "FirmwareNANDValidation.inc"

// QEMU -M values use comma-separated properties; keep all imported paths relative
// and reject symlinks and option delimiters before constructing that argument.
static NSURL *Component(NSURL *root, id relative, BOOL directory, NSError **error) {
    if (![relative isKindOfClass:NSString.class] || ![relative length] ||
        [relative hasPrefix:@"/"] || [relative containsString:@","] ||
        [relative rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) {
        *error = Failure(@"固件清单中的路径无效"); return nil;
    }
    NSURL *current = root;
    for (NSString *part in [relative pathComponents]) {
        if ([part isEqual:@".."] || [part isEqual:@"."] || [part isEqual:@"/"]) {
            *error = Failure(@"固件路径必须位于导入文件夹内"); return nil;
        }
        current = [current URLByAppendingPathComponent:part];
        NSDictionary *attributes = [[NSFileManager defaultManager] attributesOfItemAtPath:current.path error:error];
        if (!attributes || [attributes[NSFileType] isEqual:NSFileTypeSymbolicLink]) {
            if (attributes) *error = Failure(@"固件目录不能包含符号链接");
            return nil;
        }
    }
    BOOL isDirectory = NO;
    if (![[NSFileManager defaultManager] fileExistsAtPath:current.path isDirectory:&isDirectory] || isDirectory != directory) {
        *error = Failure(@"固件组件类型不正确"); return nil;
    }
    return current;
}

#import "BootProfile.inc"
#import "ModernFirmwareBackend.inc"
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
#import "KernariumLinuxPackage.inc"
#endif

static NSDictionary *Validate(NSURL *root, NSError **error) {
    NSURL *manifestURL = Component(root, @"firmware.json", NO, error);
    if (!manifestURL) return nil;
    NSData *data = [NSData dataWithContentsOfURL:manifestURL options:0 error:error];
    if (!data) return nil;
    id object = [NSJSONSerialization JSONObjectWithData:data options:0 error:error];
    if (![object isKindOfClass:NSDictionary.class]) {
        if (object) *error = Failure(@"firmware.json 必须为对象"); return nil;
    }
    NSDictionary *manifest = object;
    if ([manifest[@"format"] isEqual:@2]) {
        return ONFModernValidateManifest(root, manifest, error) ? manifest : nil;
    }
    if ([manifest[@"format"] isEqual:@3]) {
        return ONFModernValidateVResearchManifest(root, manifest, error) ? manifest : nil;
    }
    if ([manifest[@"format"] isEqual:@4]) {
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
        return ONFKernariumLinuxValidatePackage(root, manifest, error);
#else
        *error = Failure(@"当前 IPA 未内置 Kernarium Linux 用户态运行时");
        return nil;
#endif
    }
    if (![manifest[@"format"] isEqual:@1]) {
        *error = Failure(@"不支持的 firmware.json 格式"); return nil;
    }
    NSDictionary *target = FirmwareTargetProfile(manifest, error);
    if (!target) return nil;
    NSDictionary *files = manifest[@"files"];
    if (![files isKindOfClass:NSDictionary.class]) {
        *error = Failure(@"缺少 files 组件清单"); return nil;
    }
    NSSet *allowedFiles = [NSSet setWithArray:target[@"allowedFiles"]];
    for (id key in files) {
        if (![key isKindOfClass:NSString.class] || ![allowedFiles containsObject:key]) {
            *error = Failure(@"固件 files 清单含当前设备配方不支持的组件"); return nil;
        }
    }
    for (NSString *key in target[@"requiredFiles"]) {
        NSURL *file = Component(root, files[key], [key isEqual:@"nand"], error);
        if (!file) return nil;
        if ([key isEqual:@"nand"]) {
            if ([target[@"board"] isEqual:@"n72ap"]) {
                for (NSString *chip in @[@"cs0", @"cs1", @"cs2", @"cs3"]) {
                    NSString *pages = [files[key] stringByAppendingPathComponent:[chip stringByAppendingString:@".pages"]];
                    if ([[NSFileManager defaultManager] fileExistsAtPath:[root URLByAppendingPathComponent:pages].path]) {
                        if (!Component(root, pages, NO, error)) return nil;
                    } else if (!Component(root, [files[key] stringByAppendingPathComponent:chip], YES, error)) return nil;
                }
            } else if (!Component(root, [files[key] stringByAppendingPathComponent:@"geometry.json"], NO, error) ||
                       !ValidateNANDStoreShape(root, files[key], target[@"board"], error)) {
                return nil;
            }
        }
    }
    for (NSString *key in allowedFiles) {
        if ([target[@"requiredFiles"] containsObject:key] || [key isEqual:@"nand"]) continue;
        if (files[key] && !Component(root, files[key], NO, error)) return nil;
    }
    if (!ValidMachineOptions(manifest[@"machineOptions"] ?: @{}, target, error)) return nil;
    id aes = manifest[@"aesUID"];
    if (![target[@"board"] isEqual:@"n72ap"] && (aes || manifest[@"ecid"])) {
        *error = Failure(@"AES UID 与 ECID 选项仅适用于 n72ap 的直接 iBoot 配方"); return nil;
    }
    if (aes && ![@[@"legacy", @"engine", @"hardware"] containsObject:aes]) {
        *error = Failure(@"无效的 AES 模式"); return nil;
    }
    id ecid = manifest[@"ecid"];
    if (ecid && (![ecid isKindOfClass:NSString.class] || ![ecid length] ||
                 [ecid rangeOfCharacterFromSet:[[NSCharacterSet characterSetWithCharactersInString:
                   @"0123456789abcdefABCDEFx"] invertedSet]].location != NSNotFound)) {
        *error = Failure(@"无效的 ECID"); return nil;
    }
    return manifest;
}

#if defined(ONF_ENABLE_KERNARIUM_LINUX)
static atomic_bool ONFBundledKernariumLinuxRegistrationRunning = false;

static BOOL ONFBundledKernariumLinuxRegistrationActive(void) {
    return atomic_load_explicit(&ONFBundledKernariumLinuxRegistrationRunning,
                                memory_order_acquire);
}

static NSURL *ONFBundledKernariumLinuxTargetFolder(void) {
    return [Library() URLByAppendingPathComponent:@"Kernarium-Linux-Bundled"
                                       isDirectory:YES];
}

static BOOL ONFIsBundledKernariumLinuxFolder(NSURL *folder) {
    NSURL *expected = ONFBundledKernariumLinuxTargetFolder().URLByStandardizingPath;
    NSURL *actual = folder.URLByStandardizingPath;
    return actual && expected && [actual.path isEqual:expected.path];
}

static BOOL ONFIsSupersededCompactLinuxPackage(NSURL *folder,
                                                NSDictionary *manifest,
                                                NSDictionary *bundledManifest) {
    if (!bundledManifest || ONFIsBundledKernariumLinuxFolder(folder)) return NO;
    if (![manifest[@"format"] isEqual:@4] ||
        ![manifest[@"packageMode"] isEqual:@"compact-image-boot"] ||
        ![bundledManifest[@"packageMode"] isEqual:@"compact-image-boot"]) return NO;
    NSString *device = manifest[@"device"];
    NSString *build = manifest[@"build"];
    if (device.length && build.length)
        return [bundledManifest[@"device"] isEqual:device] &&
               [bundledManifest[@"build"] isEqual:build];
    NSString *name = manifest[@"name"];
    return name.length && [bundledManifest[@"name"] isEqual:name];
}

static NSString *ONFKernariumLinuxPackageFingerprint(NSDictionary *manifest) {
    NSString *rootfs = manifest[@"rootfsSHA256"];
    NSDictionary *artifacts = manifest[@"artifacts"];
    NSString *init = [artifacts isKindOfClass:NSDictionary.class]
        ? artifacts[@"initSha256"] : nil;
    if (![rootfs isKindOfClass:NSString.class] || rootfs.length < 7) return @"";
    NSString *result = [NSString stringWithFormat:@" · rootfs %@",
                        [rootfs substringToIndex:7]];
    if ([init isKindOfClass:NSString.class] && init.length >= 7)
        result = [result stringByAppendingFormat:@" · init %@",
                  [init substringToIndex:7]];
    return result;
}

static void RegisterBundledKernariumLinuxPackageImpl(void) {
    @autoreleasepool {
        NSBundle *bundle = NSBundle.mainBundle;
        NSURL *source = bundle.resourceURL ?
            [bundle.resourceURL URLByAppendingPathComponent:@"KernariumLinux" isDirectory:YES] : nil;
        NSError *error = nil;
        NSDictionary *sourceAttributes = source ?
            [NSFileManager.defaultManager attributesOfItemAtPath:source.path error:&error] : nil;
        if (!sourceAttributes ||
            ![sourceAttributes[NSFileType] isEqual:NSFileTypeDirectory]) {
            if (source) NSLog(@"Bundled Kernarium Linux resource not found: %@",
                              error.localizedDescription ?: source.path);
            return;
        }
        NSDictionary *sourceManifest = Validate(source, &error);
        if (!sourceManifest ||
            ![sourceManifest[@"packageMode"] isEqual:@"compact-image-boot"]) {
            NSLog(@"Bundled Kernarium Linux package rejected: %@",
                  error.localizedDescription ?: @"not compact-image-boot");
            return;
        }

        NSURL *target = ONFBundledKernariumLinuxTargetFolder();
        NSDictionary *targetManifest = Validate(target, &error);
        if (targetManifest) {
            NSData *sourceReceipt = [NSData dataWithContentsOfURL:
                [source URLByAppendingPathComponent:@"firmware.json"]];
            NSData *targetReceipt = [NSData dataWithContentsOfURL:
                [target URLByAppendingPathComponent:@"firmware.json"]];
            NSString *targetHash = ONFKernariumLinuxFileSHA256(
                targetManifest[@"_onfLinuxRootfsURL"], &error);
            if (sourceReceipt && [sourceReceipt isEqualToData:targetReceipt] &&
                [targetHash isEqual:targetManifest[@"rootfsSHA256"]]) {
                return;
            }
        }

        NSFileManager *files = NSFileManager.defaultManager;
        NSString *identifier = NSUUID.UUID.UUIDString;
        NSURL *staging = [Library() URLByAppendingPathComponent:
            [NSString stringWithFormat:@".kernarium-bundled-%@", identifier]
                                                       isDirectory:YES];
        if (![files copyItemAtURL:source toURL:staging error:&error]) {
            NSLog(@"Could not stage bundled Kernarium Linux package: %@",
                  error.localizedDescription);
            return;
        }
        NSDictionary *stagedManifest = Validate(staging, &error);
        if (!stagedManifest) {
            NSLog(@"Bundled Kernarium Linux staging validation failed: %@",
                  error.localizedDescription);
            [files removeItemAtURL:staging error:nil];
            return;
        }
        if (!ONFKernariumLinuxVerifyPackage(stagedManifest, &error)) {
            NSLog(@"Bundled Kernarium Linux payload verification failed: %@",
                  error.localizedDescription ?: @"unknown error");
            [files removeItemAtURL:staging error:nil];
            return;
        }

        NSURL *backup = nil;
        NSURL *preservedData = nil;
        NSURL *originalData = [target URLByAppendingPathComponent:@"linux-data.img"];
        if ([files fileExistsAtPath:target.path]) {
            if ([files fileExistsAtPath:originalData.path]) {
                preservedData = [Library() URLByAppendingPathComponent:
                    [NSString stringWithFormat:@".kernarium-data-%@", identifier]];
                if (![files moveItemAtURL:originalData toURL:preservedData error:&error]) {
                    NSLog(@"Could not preserve Kernarium data disk during update: %@",
                          error.localizedDescription);
                    [files removeItemAtURL:staging error:nil];
                    return;
                }
            }
            backup = [Library() URLByAppendingPathComponent:
                [NSString stringWithFormat:@".kernarium-bundled-old-%@", identifier]
                                                        isDirectory:YES];
            if (![files moveItemAtURL:target toURL:backup error:&error]) {
                NSLog(@"Could not replace bundled Kernarium Linux package: %@",
                      error.localizedDescription);
                if (preservedData) [files moveItemAtURL:preservedData toURL:originalData error:nil];
                [files removeItemAtURL:staging error:nil];
                return;
            }
        }
        if (![files moveItemAtURL:staging toURL:target error:&error]) {
            NSLog(@"Could not install bundled Kernarium Linux package: %@",
                  error.localizedDescription);
            if (backup) [files moveItemAtURL:backup toURL:target error:nil];
            if (preservedData) [files moveItemAtURL:preservedData toURL:originalData error:nil];
            [files removeItemAtURL:staging error:nil];
            return;
        }
        if (preservedData) {
            NSURL *installedData = [target URLByAppendingPathComponent:@"linux-data.img"];
            if (![files moveItemAtURL:preservedData toURL:installedData error:&error]) {
                NSLog(@"Could not restore Kernarium data disk after update: %@",
                      error.localizedDescription);
                NSURL *rejected = [Library() URLByAppendingPathComponent:
                    [NSString stringWithFormat:@".kernarium-bundled-rejected-%@", identifier]
                                                               isDirectory:YES];
                [files moveItemAtURL:target toURL:rejected error:nil];
                if (backup) [files moveItemAtURL:backup toURL:target error:nil];
                [files moveItemAtURL:preservedData toURL:originalData error:nil];
                return;
            }
        }
        if (backup) [files removeItemAtURL:backup error:nil];
    }
}

static void RegisterBundledKernariumLinuxPackage(void) {
    atomic_store_explicit(&ONFBundledKernariumLinuxRegistrationRunning, true,
                          memory_order_release);
    @autoreleasepool {
        RegisterBundledKernariumLinuxPackageImpl();
    }
    atomic_store_explicit(&ONFBundledKernariumLinuxRegistrationRunning, false,
                          memory_order_release);
    dispatch_async(dispatch_get_main_queue(), ^{
        [NSNotificationCenter.defaultCenter postNotificationName:@"FirmwareSourcesChanged"
                                                            object:nil];
    });
}

static void ScheduleBundledKernariumLinuxRegistration(void) {
    atomic_store_explicit(&ONFBundledKernariumLinuxRegistrationRunning, true,
                          memory_order_release);
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        RegisterBundledKernariumLinuxPackage();
    });
}
#endif

#import "ArchiveImport.inc"
#import "Diagnostics.inc"
#import "RuntimeLog.inc"
#import "IPSWDownloads.inc"
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
#import "KernariumLinuxAppleInputs.inc"
#endif
#import "FirmwareHome.inc"
#import "DeviceSkin.inc"
#import "GuestIPAInstaller.inc"

static void *RunVM(void *opaque) {
    @autoreleasepool {
        int priority = pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);
        qos_class_t actual = QOS_CLASS_UNSPECIFIED;
        int relativePriority = 0;
        int query = pthread_get_qos_class_np(pthread_self(), &actual, &relativePriority);
        fprintf(stderr, "[FIRMWARE-THREAD] role=event-loop qos=interactive result=%d "
                "actual-qos=%u qos-query=%d relative-priority=%d core-placement=os-managed\n",
                priority, (unsigned)actual, query, relativePriority);
        const char *fullAccounting = getenv("OLDNEW_FIRMWARE_PERF_ACCOUNTING");
        BOOL profileEnabled = fullAccounting && strcmp(fullAccounting, "0") && strcmp(fullAccounting, "off");
        if (profileEnabled) {
            setenv("IT_VCPU_ACCT", "10", 1);
            setenv("IT_GUEST_PROF", "1", 1);
            setenv("IT_GUEST_PROF_EVERY", "128", 1);
            setenv("IT_GUEST_PROF_DUMP", "1000", 1);
            setenv("IT_GUEST_PROF_MAX_DUMPS", "8", 1);
            setenv("IT_GUEST_PROF_TOP", "8", 1);
        } else {
            unsetenv("IT_VCPU_ACCT");
            unsetenv("IT_GUEST_PROF");
            unsetenv("IT_GUEST_PROF_EVERY");
            unsetenv("IT_GUEST_PROF_DUMP");
            unsetenv("IT_GUEST_PROF_MAX_DUMPS");
            unsetenv("IT_GUEST_PROF_TOP");
        }
        fprintf(stderr, "[FIRMWARE-DIAG] detailed-accounting=%s guest-pc-profile=%s tcti-chaining=on%c",
                profileEnabled ? "opt-in-on" : "off", profileEnabled ? "opt-in-on" : "off", 10);
        NSArray<NSString *> *arguments = (__bridge_transfer NSArray *)opaque;
        char **argv = calloc(arguments.count + 1, sizeof(char *));
        for (NSUInteger i = 0; i < arguments.count; i++) argv[i] = strdup(arguments[i].UTF8String);
        dispatch_source_t heartbeat = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER, 0, 0,
            dispatch_get_global_queue(QOS_CLASS_UTILITY, 0));
        onios_report_progress(0);
        dispatch_source_set_timer(heartbeat, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC),
                                  5 * NSEC_PER_SEC, 200 * NSEC_PER_MSEC);
        dispatch_source_set_event_handler(heartbeat, ^{
            onios_report_progress(atomic_load_explicit(&PresentedSerial, memory_order_relaxed));
        });
        dispatch_resume(heartbeat);
        fprintf(stderr, "[FIRMWARE-STAGE] engine-enter\n"); fflush(stderr);
        int status = onios_run((int)arguments.count, argv);
        dispatch_source_cancel(heartbeat);
        NSLog(@"Firmware engine stopped: %d", status);
        for (NSUInteger i = 0; i < arguments.count; i++) free(argv[i]);
        free(argv);
        dispatch_async(dispatch_get_main_queue(), ^{
            [NSNotificationCenter.defaultCenter postNotificationName:@"FirmwareEngineStopped" object:@(status)];
        });
    }
    return NULL;
}

static int FirmwareLegacyTouchAction(ONFGuestTouchAction action) {
    switch (action) {
    case ONFGuestTouchActionBegin: return QEMU_IOS_TOUCH_BEGIN;
    case ONFGuestTouchActionMove: return QEMU_IOS_TOUCH_UPDATE;
    case ONFGuestTouchActionEnd:
    case ONFGuestTouchActionCancel: return QEMU_IOS_TOUCH_END;
    }
    return QEMU_IOS_TOUCH_END;
}

@interface GuestView : UIView
@property(nonatomic) NSMutableDictionary<NSValue *, NSNumber *> *contacts;
@property(nonatomic, readonly) CGRect guestRect;
@property(nonatomic) CGSize nativeSize;
@property(nonatomic, strong) id<ONFGuestRuntimeBackend> guestBackend;
@property(nonatomic, copy) BOOL (^nativeInputAllowed)(void);
- (BOOL)refreshNativeDisplay;
- (BOOL)activateNativeDisplay;
- (void)releaseTouches;
@end

static CGFloat EffectiveNativeDisplayScale(UIView *view) {
    CGFloat scale = view.contentScaleFactor;
    if (isfinite(scale) && scale > 0) return scale;
    scale = view.window.screen.scale;
    if (isfinite(scale) && scale > 0) return scale;
    scale = view.layer.contentsScale;
    if (isfinite(scale) && scale > 0) return scale;
    return 1.0;
}

static void NormalizeNativeDisplayScale(UIView *view, CGFloat scale) {
    const CGFloat contentScale = view.contentScaleFactor;
    if (!isfinite(contentScale) || contentScale <= 0) view.contentScaleFactor = scale;
    const CGFloat layerScale = view.layer.contentsScale;
    if (!isfinite(layerScale) || layerScale <= 0) view.layer.contentsScale = scale;
}

@implementation GuestView {
    UIView *_nativeDisplay;
    CGSize _nativeGuestSize;
    CGRect _lastNativeBounds;
    CGFloat _lastNativeScale;
    CGFloat _nativeRawScale;
    BOOL _nativeRawScaleKnown;
    BOOL _nativeLayoutReported;
}
@synthesize guestBackend = _guestBackend;
@synthesize nativeSize = _nativeSize;

- (void)updateGuestRect {
    CGSize pixels = _nativeDisplay ? _nativeGuestSize : self.nativeSize;
    CGRect bounds = self.bounds;
    _guestRect = CGRectZero;
    if (!isfinite(pixels.width) || pixels.width <= 0 ||
        !isfinite(pixels.height) || pixels.height <= 0 || CGRectIsEmpty(bounds)) return;
    CGFloat scale = fmin(CGRectGetWidth(bounds) / pixels.width, CGRectGetHeight(bounds) / pixels.height);
    CGFloat width = pixels.width * scale, height = pixels.height * scale;
    if (!isfinite(width) || width <= 0 || !isfinite(height) || height <= 0) return;
    _guestRect = CGRectMake(CGRectGetMidX(bounds) - width / 2, CGRectGetMidY(bounds) - height / 2,
                            width, height);
}
- (void)setNativeSize:(CGSize)size {
    if (CGSizeEqualToSize(_nativeSize, size)) return;
    _nativeSize = size;
    [self updateGuestRect];
}
- (void)removeNativeDisplay {
    UIView *view = _nativeDisplay;
    _nativeDisplay = nil;
    _nativeGuestSize = CGSizeZero;
    _nativeRawScaleKnown = NO;
    _nativeLayoutReported = NO;
    [view removeFromSuperview];
}
- (void)setGuestBackend:(id<ONFGuestRuntimeBackend>)backend {
    id<ONFGuestRuntimeBackend> previous = _guestBackend;
    if (previous == backend) return;
    [self releaseTouches];
    if (previous != _guestBackend) return;
    _guestBackend = backend;
    self.layer.contents = nil;
    _nativeSize = CGSizeZero;
    [self removeNativeDisplay];
    [self updateGuestRect];
    (void)[self refreshNativeDisplay];
}
- (BOOL)refreshNativeDisplay {
    id<ONFGuestRuntimeBackend> backend = self.guestBackend;
    UIView *view = nil;
    if ([backend respondsToSelector:@selector(nativeDisplayView)] &&
        [backend respondsToSelector:@selector(nativeGuestDisplaySize)]) {
        view = [backend nativeDisplayView];
    }
    // The backend owns a presentation surface, not another controller's view.
    if (view && ([self isDescendantOfView:view] || (view.superview && view.superview != self))) view = nil;
    if (backend != self.guestBackend) return YES;
    if (view != _nativeDisplay || (view && view.superview != self)) {
        [self releaseTouches];
        if (backend != self.guestBackend) return YES;
        [self removeNativeDisplay];
        if (backend != self.guestBackend) return YES;
        _nativeDisplay = view;
        self.layer.contents = nil;
        _nativeSize = CGSizeZero;
        if (view) {
            view.userInteractionEnabled = NO;
            view.accessibilityElementsHidden = YES;
            view.translatesAutoresizingMaskIntoConstraints = YES;
            view.autoresizingMask = UIViewAutoresizingNone;
            [self addSubview:view];
        }
        [self updateGuestRect];
        [self setNeedsLayout];
    }
    if (!view) return NO;
    CGSize size = [backend nativeGuestDisplaySize];
    if (backend != self.guestBackend || view != _nativeDisplay) return YES;
    if (!CGSizeEqualToSize(_nativeGuestSize, size)) {
        [self releaseTouches];
        if (backend != self.guestBackend) return YES;
        _nativeGuestSize = size;
        _nativeLayoutReported = NO;
        [self updateGuestRect];
        [self setNeedsLayout];
    }
    return YES;
}
- (void)didMoveToWindow {
    [super didMoveToWindow];
    if (!self.window) {
        _nativeLayoutReported = NO;
        [self releaseTouches];
    } else if (_nativeDisplay) {
        [self setNeedsLayout];
    }
}
- (void)layoutSubviews {
    [super layoutSubviews];
    [self updateGuestRect];
    UIView *view = _nativeDisplay;
    if (!view || view.superview != self) return;
    view.frame = self.guestRect;
    [view layoutIfNeeded];
    if (view != _nativeDisplay || view.superview != self) return;
    CGRect bounds = view.bounds;
    if (!self.window || view.window != self.window || CGRectIsEmpty(self.guestRect) ||
        CGRectIsEmpty(bounds)) {
        _nativeLayoutReported = NO;
        [self releaseTouches];
        return;
    }
    const CGFloat rawScale = view.contentScaleFactor;
    if (!_nativeRawScaleKnown) {
        _nativeRawScale = rawScale;
        _nativeRawScaleKnown = YES;
    }
    CGFloat scale = EffectiveNativeDisplayScale(view);
    NormalizeNativeDisplayScale(view, scale);
    if (_nativeLayoutReported && CGRectEqualToRect(_lastNativeBounds, bounds) && _lastNativeScale == scale) return;
    _lastNativeBounds = bounds;
    _lastNativeScale = scale;
    _nativeLayoutReported = YES;
    id<ONFGuestRuntimeBackend> backend = self.guestBackend;
    if ([backend respondsToSelector:@selector(nativeDisplayViewDidLayout:)]) {
        [backend nativeDisplayViewDidLayout:view];
    }
}
- (BOOL)activateNativeDisplay {
    UIView *view = _nativeDisplay;
    id<ONFGuestRuntimeBackend> backend = self.guestBackend;
    const BOOL eligible = view && view.superview == self && self.window &&
        view.window == self.window && !CGRectIsEmpty(self.guestRect) &&
        !CGRectIsEmpty(view.bounds) && backend &&
        [backend respondsToSelector:@selector(nativeDisplayViewDidLayout:)];
    const CGFloat rawScale = _nativeRawScaleKnown
        ? _nativeRawScale : view.contentScaleFactor;
    const CGFloat scale = EffectiveNativeDisplayScale(view);
    fprintf(stderr, "[HOST-NATIVE-DISPLAY] activate=%d attached=%d guest-window=%d "
                    "native-window=%d guest=%.0fx%.0f native=%.0fx%.0f "
                    "raw-scale=%.2f effective-scale=%.2f\n",
            eligible, view.superview == self, self.window != nil, view.window != nil,
            self.guestRect.size.width, self.guestRect.size.height,
            view.bounds.size.width, view.bounds.size.height,
            rawScale, scale);
    fflush(stderr);
    if (!eligible) return NO;
    NormalizeNativeDisplayScale(view, scale);
    _lastNativeBounds = view.bounds;
    _lastNativeScale = scale;
    _nativeLayoutReported = YES;
    [backend nativeDisplayViewDidLayout:view];
    return YES;
}
- (instancetype)init {
    if ((self = [super initWithFrame:CGRectZero])) {
        self.multipleTouchEnabled = YES;
        self.backgroundColor = UIColor.blackColor;
        self.layer.contentsGravity = kCAGravityResizeAspect;
        _contacts = [NSMutableDictionary dictionary];
    }
    return self;
}
- (void)deliver:(UITouch *)touch phase:(ONFGuestTouchAction)phase {
    if (CGRectIsEmpty(self.guestRect) || (_nativeDisplay && (!_nativeLayoutReported ||
        !self.window || _nativeDisplay.window != self.window || !self.guestBackend.isRunning ||
        UIApplication.sharedApplication.applicationState != UIApplicationStateActive ||
        (self.nativeInputAllowed && !self.nativeInputAllowed())))) {
        [self releaseTouches];
        return;
    }
    NSValue *key = [NSValue valueWithNonretainedObject:touch];
    NSNumber *slot = self.contacts[key];
    CGPoint point = [touch locationInView:self];
    if (!slot && phase == ONFGuestTouchActionBegin && CGRectContainsPoint(self.guestRect, point)) {
        NSInteger maximum = self.guestBackend ? self.guestBackend.maximumContacts : 2;
        for (NSInteger i = 0; i < maximum; i++) {
            if (![self.contacts.allValues containsObject:@(i)]) {
                slot = @(i); self.contacts[key] = slot; break;
            }
        }
    }
    if (!slot) return;
    double x = fmin(1, fmax(0, (point.x - self.guestRect.origin.x) / self.guestRect.size.width));
    double y = fmin(1, fmax(0, (point.y - self.guestRect.origin.y) / self.guestRect.size.height));
    if (self.guestBackend) {
        if (![self.guestBackend touchSlot:slot.unsignedIntValue action:phase
                            normalizedX:x normalizedY:y] && phase == ONFGuestTouchActionBegin) {
            [self.contacts removeObjectForKey:key];
        }
    } else {
        int legacyPhase = FirmwareLegacyTouchAction(phase);
        if (slot.intValue == 0) qemu_ios_ui_touch(0, legacyPhase, x, y);
        else qemu_ios_ui_touch2(legacyPhase, x, y);
    }
    if (phase == ONFGuestTouchActionEnd || phase == ONFGuestTouchActionCancel)
        [self.contacts removeObjectForKey:key];
}
- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    for (UITouch *touch in touches) [self deliver:touch phase:ONFGuestTouchActionBegin];
}
- (void)touchesMoved:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    for (UITouch *touch in touches) [self deliver:touch phase:ONFGuestTouchActionMove];
}
- (void)touchesEnded:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    for (UITouch *touch in touches) [self deliver:touch phase:ONFGuestTouchActionEnd];
}
- (void)touchesCancelled:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    for (UITouch *touch in touches) [self deliver:touch phase:ONFGuestTouchActionCancel];
}
- (void)releaseTouches {
    id<ONFGuestRuntimeBackend> backend = self.guestBackend;
    NSArray<NSNumber *> *slots = self.contacts.allValues;
    [self.contacts removeAllObjects];
    if (backend) {
        for (NSNumber *slot in slots) {
            [backend touchSlot:slot.unsignedIntValue action:ONFGuestTouchActionCancel normalizedX:0 normalizedY:0];
        }
    } else {
        if ([slots containsObject:@0]) qemu_ios_ui_touch(0, QEMU_IOS_TOUCH_END, 0, 0);
        if ([slots containsObject:@1]) qemu_ios_ui_touch2(QEMU_IOS_TOUCH_END, 0, 0);
    }
}
@end

#if defined(ONF_ENABLE_KERNARIUM_LINUX)
#import "HostBatteryStatus.h"

@interface ONFKernariumSettingsController : UITableViewController
@property(nonatomic) uint32_t guestMemoryMiB;
@property(nonatomic, copy) NSString *jitStatus;
@property(nonatomic, copy) NSDictionary<NSString *, NSString *> *(^liveStatusProvider)(void);
@property(nonatomic, copy) dispatch_block_t importAction;
@property(nonatomic) BOOL importEnabled;
@property(nonatomic) BOOL restoreBatteryMonitoring;
@property(nonatomic) BOOL hostVulkanEnabled;
@property(nonatomic) BOOL guestGPUPayloadVerified;
@property(nonatomic, strong) NSTimer *refreshTimer;
@property(nonatomic, copy) NSArray<NSArray<NSDictionary *> *> *rows;
- (instancetype)initWithGuestMemoryMiB:(uint32_t)guestMemoryMiB
                             jitStatus:(NSString *)jitStatus
                         importEnabled:(BOOL)importEnabled
                          importAction:(dispatch_block_t)importAction;
@end

@implementation ONFKernariumSettingsController
- (instancetype)initWithGuestMemoryMiB:(uint32_t)guestMemoryMiB
                             jitStatus:(NSString *)jitStatus
                         importEnabled:(BOOL)importEnabled
                          importAction:(dispatch_block_t)importAction {
    if (!(self = [super initWithStyle:UITableViewStyleInsetGrouped])) return nil;
    _guestMemoryMiB = guestMemoryMiB;
    _jitStatus = [jitStatus copy];
    _importEnabled = importEnabled;
    _importAction = [importAction copy];
    return self;
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = @"设置";
    self.navigationItem.largeTitleDisplayMode = UINavigationItemLargeTitleDisplayModeNever;
    self.tableView.rowHeight = UITableViewAutomaticDimension;
    self.tableView.estimatedRowHeight = 66;
    [self refreshStatus];
}
- (void)viewWillAppear:(BOOL)animated {
    [super viewWillAppear:animated];
    UIDevice *device = UIDevice.currentDevice;
    if (!device.batteryMonitoringEnabled) {
        device.batteryMonitoringEnabled = YES;
        self.restoreBatteryMonitoring = YES;
    }
    [self refreshStatus];
    [self.refreshTimer invalidate];
    self.refreshTimer = [NSTimer scheduledTimerWithTimeInterval:1.0 target:self
        selector:@selector(refreshStatus:) userInfo:nil repeats:YES];
}
- (void)viewWillDisappear:(BOOL)animated {
    [super viewWillDisappear:animated];
    [self.refreshTimer invalidate];
    self.refreshTimer = nil;
    if (self.restoreBatteryMonitoring) {
        UIDevice.currentDevice.batteryMonitoringEnabled = NO;
        self.restoreBatteryMonitoring = NO;
    }
}
- (NSString *)memoryStringForBytes:(uint64_t)bytes {
    return [NSString stringWithFormat:@"%.0f MiB", (double)bytes / (1024.0 * 1024.0)];
}
- (void)refreshStatus {
    ONFKernariumLinuxMemorySnapshot snapshot = {};
    const BOOL hasSnapshot = ONFKernariumLinuxReadMemorySnapshot(&snapshot);
    NSDictionary<NSString *, NSString *> *liveStatus =
        self.liveStatusProvider ? self.liveStatusProvider() : nil;
    const uint32_t requested = hasSnapshot && snapshot.runtime_running
        ? snapshot.requested_guest_mib : self.guestMemoryMiB;
    NSMutableArray<NSDictionary *> *statusRows = [NSMutableArray array];
    NSString *admission = @"尚未由运行时测量准入。";
    if (hasSnapshot) {
        admission = [NSString stringWithFormat:
            @"最近一次运行时检查：%@；可请求上限 %u MiB。",
            snapshot.guest_memory_admitted ? @"准入" : @"未准入",
            snapshot.guest_memory_ceiling_mib];
    }
    [statusRows addObject:@{
        @"title": @"Linux / iDroid 客体 RAM 请求",
        @"detail": liveStatus[@"guestMemory"] ?: [NSString stringWithFormat:
            @"%u MiB；%@ 这是客体请求值，不代表宿主已为其保留同等物理内存。",
            requested, admission],
    }];
    NSString *guestHeld = liveStatus[@"guestHeld"];
    if (!guestHeld && hasSnapshot && snapshot.live_statistics_available) {
        guestHeld = [NSString stringWithFormat:@"客体 RAM %@，当前由宿主持有 %@。",
            [self memoryStringForBytes:snapshot.guest_memory_bytes],
            [self memoryStringForBytes:snapshot.guest_memory_held_bytes]];
    }
    [statusRows addObject:@{@"title": @"客体 RAM 实际持有",
        @"detail": guestHeld ?: @"客体未运行；实际占用在启动后读取。"}];

    NSString *authorization = @"启动时读取实际 entitlement；工程只声明请求，不代表签名已获授权。";
    if (hasSnapshot) {
        authorization = [NSString stringWithFormat:
            @"increased-memory-limit：%@；EVA：%@；物理 RAM：%@；运行时客体上限：%u MiB。EVA 扩大可映射地址空间，不增加物理 RAM。",
            snapshot.increased_memory_limit ? @"已授予" : @"未授予",
            snapshot.extended_virtual_addressing ? @"已授予" : @"未授予",
            [self memoryStringForBytes:snapshot.physical_memory_bytes],
            snapshot.guest_memory_ceiling_mib];
    }
    if (liveStatus[@"memoryAuthorization"]) {
        authorization = liveStatus[@"memoryAuthorization"];
    }
    [statusRows addObject:@{@"title": @"内存 entitlement / EVA", @"detail": authorization}];

    NSString *gpu = @"GPU 使用共享设备内存，不是单独的固定 VRAM；预算在客体启动时计算。";
    NSString *gpuShortfall = snapshot.gpu_plan_short_of_floor
        ? @"启动计划低于 352 MiB 安全底线；按 Kernarium/iDroid 上游策略仍继续尝试启动，宿主可能因内存压力终止。"
        : @"";
    if (hasSnapshot && snapshot.live_statistics_available) {
        gpu = [NSString stringWithFormat:
            @"实时 GPU 预算 %@，已用 %@，客体收到的显存分配拒绝次数 %llu。预算计入共享设备内存与驱动保留。%@",
            [self memoryStringForBytes:snapshot.gpu_memory_budget_bytes],
            [self memoryStringForBytes:snapshot.gpu_memory_used_bytes],
            (unsigned long long)snapshot.gpu_memory_refusals,
            gpuShortfall];
    } else if (hasSnapshot && snapshot.gpu_plan_bytes) {
        gpu = [NSString stringWithFormat:
            @"%@预算 %@；进程限制 %@；可用空间 %@；客体 %@；引擎 %@；应用 %@；余量 %@。%@这是共享设备内存的运行时预算，不是额外预留的 VRAM。",
            snapshot.runtime_running ? @"本次启动" : @"最近一次启动计划",
            [self memoryStringForBytes:snapshot.gpu_plan_bytes],
            snapshot.process_limit_bytes
                ? [self memoryStringForBytes:snapshot.process_limit_bytes] : @"系统未报告",
            [self memoryStringForBytes:snapshot.gpu_plan_available_bytes],
            [self memoryStringForBytes:snapshot.gpu_plan_guest_bytes],
            [self memoryStringForBytes:snapshot.gpu_plan_engine_bytes],
            [self memoryStringForBytes:snapshot.gpu_plan_application_bytes],
            [self memoryStringForBytes:snapshot.gpu_plan_headroom_bytes],
            gpuShortfall];
    }
    if (liveStatus[@"gpu"]) gpu = liveStatus[@"gpu"];
    [statusRows addObject:@{@"title": @"GPU 共享内存", @"detail": gpu}];
    [statusRows addObject:@{
        @"title": @"iDroidmony Vulkan / Venus",
        @"detail": self.guestGPUPayloadVerified
            ? @"仅对下次启动生效。客体 vGPU payload 已通过包清单准入；仍须在客体日志看到 Venus/SBRendererService 绘制成功，才能确认 GPU 已实际渲染。桌面合成仍走 CPU。"
            : @"当前 guest package 未包含已验证的 iDroid vGPU / Metal payload；即使宿主 GPU 可用，开启此开关也不会启用客体 GPU。",
        @"action": @"host-vulkan",
        @"selected": @(self.hostVulkanEnabled),
        @"enabled": @(self.guestGPUPayloadVerified),
    }];
    [statusRows addObject:@{
        @"title": @"JIT",
        @"detail": liveStatus[@"jit"] ?: self.jitStatus ?: @"当前未运行。",
    }];
    UIDevice *device = UIDevice.currentDevice;
    NSInteger batteryPercent = ONFHostBatteryPercent(device.batteryLevel);
    NSString *batteryLevel = batteryPercent == NSNotFound ? @"电量未知"
        : [NSString stringWithFormat:@"%ld%%", (long)batteryPercent];
    NSString *chargeState;
    switch (ONFHostBatteryState(device.batteryState)) {
        case UIDeviceBatteryStateUnplugged: chargeState = @"未连接电源"; break;
        case UIDeviceBatteryStateCharging: chargeState = @"充电中"; break;
        case UIDeviceBatteryStateFull: chargeState = @"已充满"; break;
        default: chargeState = @"充电状态未知"; break;
    }
    [statusRows addObject:@{
        @"title": @"宿主电池",
        @"detail": [NSString stringWithFormat:
            @"%@ · %@（不代表客体电量）", batteryLevel, chargeState],
    }];

    NSArray<NSArray<NSDictionary *> *> *rows = @[
        statusRows,
        @[@{
            @"title": @"导入底层 Linux（可选）",
            @"detail": !self.importEnabled
                ? @"本次会话不可导入；停止后请重开宿主。"
                : @"选择已准备好的 Linux package 文件夹。",
            @"action": @"import",
            @"enabled": @(self.importEnabled),
        }],
    ];
    if ([self.rows isEqualToArray:rows]) return;
    if (![self.rows isEqualToArray:rows]) {
        self.rows = rows;
        [self.tableView reloadData];
    }
}
- (void)hostVulkanSwitchChanged:(UISwitch *)sender {
    self.hostVulkanEnabled = sender.isOn;
    [[NSUserDefaults standardUserDefaults]
        setBool:self.hostVulkanEnabled forKey:@"ONFIDroidmonyHostVulkanEnabled"];
    [self refreshStatus];
}
- (void)refreshStatus:(NSTimer *)timer {
    (void)timer;
    [self refreshStatus];
}
- (NSInteger)numberOfSectionsInTableView:(UITableView *)tableView {
    (void)tableView;
    return self.rows.count;
}
- (NSInteger)tableView:(UITableView *)tableView numberOfRowsInSection:(NSInteger)section {
    (void)tableView;
    return self.rows[(NSUInteger)section].count;
}
- (NSString *)tableView:(UITableView *)tableView titleForHeaderInSection:(NSInteger)section {
    (void)tableView;
    return section == 0 ? @"运行时" : @"底层 Linux";
}
- (UITableViewCell *)tableView:(UITableView *)tableView
         cellForRowAtIndexPath:(NSIndexPath *)indexPath {
    NSDictionary *row = self.rows[(NSUInteger)indexPath.section][(NSUInteger)indexPath.row];
    UITableViewCell *cell = [[UITableViewCell alloc] initWithStyle:UITableViewCellStyleSubtitle
                                                   reuseIdentifier:nil];
    cell.textLabel.text = row[@"title"];
    cell.detailTextLabel.text = row[@"detail"];
    cell.detailTextLabel.numberOfLines = 0;
    if ([row[@"action"] isEqual:@"import"]) {
        const BOOL enabled = [row[@"enabled"] boolValue];
        cell.accessoryType = enabled ? UITableViewCellAccessoryDisclosureIndicator
                                     : UITableViewCellAccessoryNone;
        cell.selectionStyle = enabled ? UITableViewCellSelectionStyleDefault
                                      : UITableViewCellSelectionStyleNone;
        cell.textLabel.textColor = enabled ? self.view.tintColor : UIColor.tertiaryLabelColor;
    } else if ([row[@"action"] isEqual:@"host-vulkan"]) {
        UISwitch *toggle = [[UISwitch alloc] init];
        toggle.on = [row[@"selected"] boolValue];
        toggle.enabled = [row[@"enabled"] boolValue];
        [toggle addTarget:self action:@selector(hostVulkanSwitchChanged:)
          forControlEvents:UIControlEventValueChanged];
        cell.accessoryView = toggle;
        cell.selectionStyle = UITableViewCellSelectionStyleNone;
        cell.selectionStyle = UITableViewCellSelectionStyleNone;
    } else {
        cell.selectionStyle = UITableViewCellSelectionStyleNone;
    }
    return cell;
}
- (void)tableView:(UITableView *)tableView didSelectRowAtIndexPath:(NSIndexPath *)indexPath {
    [tableView deselectRowAtIndexPath:indexPath animated:YES];
    if (indexPath.section != 1 || indexPath.row != 0 ||
        ![self.rows[1][0][@"enabled"] boolValue]) return;
    if (self.importAction) self.importAction();
}
@end
#endif

@interface FirmwareController : UIViewController <UIDocumentPickerDelegate
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    , ONFKernariumLinuxProvisioningObserver
#endif
>
@property(nonatomic) UIStackView *list;
@property(nonatomic) UIScrollView *homeScroll;
@property(nonatomic) UILabel *status;
@property(nonatomic) GuestView *guest;
@property(nonatomic) FirmwareDeviceSkin *skin;
@property(nonatomic, strong) id<ONFGuestRuntimeBackend> guestBackend;
@property(nonatomic, strong) ONFStikDebugHandshake *stikDebugHandshake;
@property(nonatomic) BOOL modernDebuggerAttachedForLaunch;
@property(nonatomic) CADisplayLink *displayLink;
@property(nonatomic) BOOL started;
@property(nonatomic) BOOL paused;
@property(nonatomic) uint64_t serial;
@property(nonatomic, strong) UIBarButtonItem *pauseButton;
@property(nonatomic, strong) UIBarButtonItem *shutdownButton;
@property(nonatomic) BOOL shuttingDown;
@property(nonatomic) BOOL engineEnded;
@property(nonatomic) BOOL poweredOff;
@property(nonatomic) BOOL restarting;
@property(nonatomic, copy) NSString *guestBackendName;
@property(nonatomic, copy) NSString *runtimeRunID;
@property(nonatomic, copy) NSString *lastIDroidmonyJITFailure;
@property(nonatomic) BOOL pausedForBackground;
@property(nonatomic) CFTimeInterval backgroundAt;
@property(nonatomic) NSUInteger modernJITWaitGeneration;
@property(nonatomic) NSURL *activeFolder;
@property(nonatomic) BOOL ipaPicker;
@property(nonatomic) BOOL linuxPicker;
@property(nonatomic) BOOL importingFirmware;
@property(nonatomic, copy) NSURL *linuxVerificationFolder;
@property(nonatomic, strong) NSDictionary *verifiedLinuxManifest;
@property(nonatomic, copy) NSURL *verifiedLinuxManifestFolder;
@property(nonatomic, copy) NSArray<NSDictionary *> *verifiedLinuxAppleInputs;
@property(nonatomic) BOOL linuxWaitingForInputDownload;
@property(nonatomic, copy) NSURL *linuxPendingInputsFolder;
@property(nonatomic, copy) NSURL *linuxPendingDownloadFolder;
@property(nonatomic) NSString *guestVersion;
@property(nonatomic) GuestIPAInstaller *installer;
@property(nonatomic, strong) UIBarButtonItem *logButton;
@property(nonatomic, strong) UIBarButtonItem *importButton;
- (void)start:(NSURL *)folder;
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
@property(nonatomic, strong) UIBarButtonItem *settingsButton;
@property(nonatomic) uint32_t linuxGuestMemoryMiB;
@property(nonatomic) uint32_t linuxGuestProcessorCount;
@property(nonatomic, copy) ONFKernariumLinuxCacheRepairInputsCompletion
    linuxCacheRepairInputsCompletion;
@property(nonatomic) BOOL linuxCacheRepairInputsResolving;
@property(nonatomic) BOOL linuxCacheRepairDownloadStarted;
@property(nonatomic) BOOL linuxCacheRepairRetryScheduled;
@property(nonatomic, copy) NSURL *linuxCacheRepairDownloadFolder;
@property(nonatomic, strong) ONFCacheRepairCancellation *linuxCacheRepairCancellation;
@property(nonatomic) NSUInteger linuxCacheRepairInputsGeneration;
@property(nonatomic) BOOL guestGPUPayloadVerified;
#endif
@property(nonatomic) BOOL modernJITReady;
@property(nonatomic) BOOL modernJITRequestPending;
@property(nonatomic) uint64_t frameCount;
@property(nonatomic) uint64_t frameBusy;
@property(nonatomic) double frameReportAt;
@property(nonatomic) double frameCopyTime;
@property(nonatomic) double frameImageTime;
@end

@implementation FirmwareController
- (void)viewWillAppear:(BOOL)animated {
    [super viewWillAppear:animated];
    if (self.started && !self.engineEnded && !self.poweredOff) [self runtimeChrome];
}
- (void)runtimeChrome {
    self.title = @""; self.navigationItem.title = @"";
    self.navigationItem.largeTitleDisplayMode = UINavigationItemLargeTitleDisplayModeNever;
    self.navigationItem.titleView = [[UIView alloc] initWithFrame:CGRectMake(0,0,1,1)];
    self.pauseButton.image = [UIImage systemImageNamed:self.paused ? @"play.fill" : @"pause.fill"];
    self.pauseButton.accessibilityLabel = self.paused ? @"继续" : @"暂停";
    self.logButton.image = [UIImage systemImageNamed:@"doc.text.magnifyingglass"]; self.logButton.accessibilityLabel = @"运行日志";
    self.shutdownButton.image = [UIImage systemImageNamed:@"power"]; self.shutdownButton.accessibilityLabel = @"关机";
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    if ([self.guestBackendName isEqual:@"Kernarium Linux + ikernel"] ||
        [self.guestBackendName isEqual:@"iDroidmony JIT Linux + iDroid ikernel"]) {
        self.navigationItem.rightBarButtonItems = @[self.shutdownButton,self.pauseButton,self.logButton,self.settingsButton];
    } else {
        self.navigationItem.rightBarButtonItems = @[self.shutdownButton,self.pauseButton,self.logButton];
    }
#else
    self.navigationItem.rightBarButtonItems = @[self.shutdownButton,self.pauseButton,self.logButton];
#endif
    UIBarButtonItem *home = [[UIBarButtonItem alloc] initWithImage:[UIImage systemImageNamed:@"house"]
        style:UIBarButtonItemStylePlain target:self action:@selector(home)]; home.accessibilityLabel = @"Home";
    if (self.guestBackend) {
        self.navigationItem.leftBarButtonItems = @[home];
    } else {
        UIBarButtonItem *install = [[UIBarButtonItem alloc] initWithImage:[UIImage systemImageNamed:@"square.and.arrow.down"]
            style:UIBarButtonItemStylePlain target:self action:@selector(importIPA)]; install.accessibilityLabel = @"导入 IPA 并安装";
        self.navigationItem.leftBarButtonItems = @[home,install];
    }
}
- (void)viewDidAppear:(BOOL)animated {
    [super viewDidAppear:animated];
    if (self.started && !self.engineEnded) fprintf(stderr,"[HOST-RUNTIME-UI] controller=%s skin=%s screen-in-skin=%d title-length=%lu buttons=%lu\n",
        class_getName(self.class),class_getName(self.skin.class),self.guest.superview==self.skin,
        (unsigned long)self.navigationItem.title.length,(unsigned long)self.navigationItem.rightBarButtonItems.count);
}
- (void)viewDidLoad {
    [super viewDidLoad];
    self.title = @"OldNew 固件";
    self.view = [[FirmwareBackground alloc] initWithFrame:self.view.bounds];
    self.navigationController.navigationBar.prefersLargeTitles = YES;
    self.importButton = [[UIBarButtonItem alloc] initWithTitle:@"导入文件夹"
        style:UIBarButtonItemStylePlain target:self action:@selector(importFolder)];
    self.logButton = [[UIBarButtonItem alloc] initWithTitle:@"运行日志"
        style:UIBarButtonItemStylePlain target:self action:@selector(showLogs)];
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    self.settingsButton = [[UIBarButtonItem alloc] initWithImage:[UIImage systemImageNamed:@"gearshape"]
        style:UIBarButtonItemStylePlain target:self action:@selector(showSettings:)];
    self.settingsButton.accessibilityLabel = @"设置";
    self.linuxGuestMemoryMiB = 4096;
    self.linuxGuestProcessorCount = 2;
    self.navigationItem.rightBarButtonItems = @[self.importButton, self.logButton, self.settingsButton];
#else
    self.navigationItem.rightBarButtonItems = @[self.importButton, self.logButton];
#endif
    self.list = [[UIStackView alloc] init];
    self.list.axis = UILayoutConstraintAxisVertical;
    self.list.spacing = 16;
    self.list.translatesAutoresizingMaskIntoConstraints = NO;
    self.homeScroll = [UIScrollView new]; self.homeScroll.alwaysBounceVertical = YES;
    self.homeScroll.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.homeScroll]; [self.homeScroll addSubview:self.list];
    [NSLayoutConstraint activateConstraints:@[
        [self.homeScroll.leadingAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.leadingAnchor],
        [self.homeScroll.trailingAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.trailingAnchor],
        [self.homeScroll.topAnchor constraintEqualToAnchor:self.view.topAnchor],
        [self.homeScroll.bottomAnchor constraintEqualToAnchor:self.view.bottomAnchor],
        [self.list.leadingAnchor constraintEqualToAnchor:self.homeScroll.contentLayoutGuide.leadingAnchor constant:16],
        [self.list.trailingAnchor constraintEqualToAnchor:self.homeScroll.contentLayoutGuide.trailingAnchor constant:-16],
        [self.list.topAnchor constraintEqualToAnchor:self.homeScroll.contentLayoutGuide.topAnchor constant:16],
        [self.list.bottomAnchor constraintEqualToAnchor:self.homeScroll.contentLayoutGuide.bottomAnchor constant:-24],
        [self.list.widthAnchor constraintEqualToAnchor:self.homeScroll.frameLayoutGuide.widthAnchor constant:-32]]];
    self.status = [UILabel new]; self.status.numberOfLines = 0;
    self.status.font = [UIFont preferredFontForTextStyle:UIFontTextStyleSubheadline]; self.status.textColor = UIColor.secondaryLabelColor;
    [self.list addArrangedSubview:self.status];
    [self refresh];
    if (PreviousLaunchInterrupted) self.status.text = @"上次固件启动未正常结束，日志已保存在 Documents/Firmware-host-previous.log。";
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(engineStopped:)
        name:@"FirmwareEngineStopped" object:nil];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(memoryWarning:)
        name:UIApplicationDidReceiveMemoryWarningNotification object:nil];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(sourcesChanged:)
        name:@"FirmwareSourcesChanged" object:nil];
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(inputsDownloadChanged:)
        name:IPSWChanged object:nil];
#endif
    [[NSNotificationCenter defaultCenter] addObserver:self selector:@selector(background)
        name:UIApplicationWillResignActiveNotification object:nil];
    [[NSNotificationCenter defaultCenter] addObserver:self selector:@selector(foreground)
        name:UIApplicationDidBecomeActiveNotification object:nil];
}
- (void)error:(NSError *)error {
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"固件" message:error.localizedDescription
        preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:@"好" style:UIAlertActionStyleDefault handler:nil]];
    [self presentViewController:alert animated:YES completion:nil];
}
- (void)showLogs {
    UINavigationController *navigation = [[UINavigationController alloc] initWithRootViewController:[FirmwareLogController new]];
    [self presentViewController:navigation animated:YES completion:nil];
}
- (void)showDownloads {
    IPSWDownloadsController *controller = [IPSWDownloadsController new];
    [self.navigationController pushViewController:controller animated:YES];
}
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
- (NSString *)currentJITStatus {
    if (self.started && !self.engineEnded && !self.poweredOff &&
        self.guestBackend &&
        [self.guestBackendName isEqual:@"iDroidmony JIT Linux + iDroid ikernel"]) {
        const BOOL receivedFrame = [self.guestBackend respondsToSelector:
            @selector(hasReceivedDisplayFrame)] &&
            [self.guestBackend hasReceivedDisplayFrame];
        const BOOL prepared = [self.guestBackend isExecutionPrepared];
        const uint64_t cacheBytes = prepared &&
            [self.guestBackend respondsToSelector:@selector(jitCodeCacheBytes)]
            ? [self.guestBackend jitCodeCacheBytes] : 0;
        return prepared
            ? ONFIDroidmonyJITReadyDetail(cacheBytes, self.paused, receivedFrame,
                [self.guestBackend isReady] && [self.guestBackend isRunning])
            : ONFIDroidmonyExecutionDetail(NO, self.paused, receivedFrame, NO);
    }
    if (self.started && !self.engineEnded && !self.poweredOff &&
        self.guestBackend &&
        [self.guestBackendName isEqual:@"Kernarium Linux + ikernel"]) {
        const BOOL prepared = ONFKernariumLinuxJITMatchesPrepared(
            self.linuxGuestMemoryMiB, self.linuxGuestProcessorCount);
        return prepared
            ? @"Kernarium Linux：JIT 已准备并匹配当前内存/vCPU 配置。"
            : @"Kernarium Linux：JIT 尚未准备或配置不匹配；客体未使用 Gadgets 回退。";
    }
    if (self.started && !self.engineEnded && !self.poweredOff && self.guestBackend) {
#if TARGET_OS_SIMULATOR
        return self.modernJITReady
            ? @"模拟器宿主已准备 QEMU TCG JIT；此路径不使用 StikDebug。"
            : @"模拟器宿主正在准备 QEMU TCG JIT。";
#else
        return self.modernJITReady
            ? @"现代 QEMU 原生 TCG JIT 已通过 StikDebug prepare/detach 就绪门。"
            : @"现代 QEMU 正在等待原生 TCG JIT prepare/detach 就绪门；仅附加 debugger 不算 JIT 就绪。";
#endif
    }
    if (!self.engineEnded && self.modernJITRequestPending) {
        return @"正在等待调试器附加或 JIT 准备完成；客体尚未开始执行。";
    }
    if (self.engineEnded && self.lastIDroidmonyJITFailure.length &&
        [self.guestBackendName isEqual:@"iDroidmony JIT Linux + iDroid ikernel"]) {
        return self.lastIDroidmonyJITFailure;
    }
    return self.started && !self.engineEnded && !self.poweredOff
        ? @"当前 ARM32 客体使用解释执行；没有请求宿主 JIT。"
        : @"当前未运行。";
}
- (NSDictionary<NSString *, NSString *> *)currentRuntimeSettingsStatus {
    NSMutableDictionary<NSString *, NSString *> *status =
        [@{@"jit": [self currentJITStatus]} mutableCopy];
    const BOOL isRunningIDroidmonySession = self.started && !self.engineEnded &&
        !self.poweredOff && self.guestBackend &&
        [self.guestBackendName isEqual:@"iDroidmony JIT Linux + iDroid ikernel"];
    if (isRunningIDroidmonySession) {
        status[@"guestMemory"] = [NSString stringWithFormat:
            @"%u MiB 请求的 guest RAM；这是运行参数，不是宿主已承诺或已驻留的物理内存。",
            self.linuxGuestMemoryMiB];
        status[@"guestHeld"] = @"当前 iDroidmony 后端未提供 guest/宿主 RAM 驻留量采样；不能从启动请求推算实际占用。";
        status[@"memoryAuthorization"] = @"当前 iDroidmony 会话没有 Kernarium entitlement/EVA 采样；不显示其他后端的内存快照。";
        id<ONFGuestRuntimeBackend> backend = self.guestBackend;
        status[@"gpu"] = [backend respondsToSelector:@selector(hostVulkanStatus)]
            ? [backend hostVulkanStatus] : @"当前后端未报告 Venus 状态。";
    }
    return status.copy;
}
- (void)showSettings:(UIBarButtonItem *)sender {
    (void)sender;
    NSString *jitStatus = [self currentJITStatus];
    __weak typeof(self) weakSelf = self;
    ONFKernariumSettingsController *settings = [[ONFKernariumSettingsController alloc]
        initWithGuestMemoryMiB:self.linuxGuestMemoryMiB
        jitStatus:jitStatus
        importEnabled:!self.started
        importAction:^{
            [weakSelf.navigationController popViewControllerAnimated:YES];
            dispatch_async(dispatch_get_main_queue(), ^{ [weakSelf importLinuxFolder]; });
        }];
    settings.liveStatusProvider = ^NSDictionary<NSString *, NSString *> *{
        return [weakSelf currentRuntimeSettingsStatus] ?: @{};
    };
    settings.hostVulkanEnabled = [[NSUserDefaults standardUserDefaults]
        boolForKey:@"ONFIDroidmonyHostVulkanEnabled"];
    settings.guestGPUPayloadVerified =
        [self.verifiedLinuxManifest[@"_onfLinuxGuestGPUPayloadVerified"] boolValue];
    [self.navigationController pushViewController:settings animated:YES];
}
#endif
- (void)sourcesChanged:(NSNotification *)notification { [self refresh]; }
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
- (void)finishLinuxCacheRepairInputs:(NSArray<NSDictionary *> *)inputs
                               error:(NSError *)error {
    ONFKernariumLinuxCacheRepairInputsCompletion completion =
        self.linuxCacheRepairInputsCompletion;
    ONFCacheRepairCancellation *cancellation = self.linuxCacheRepairCancellation;
    if (cancellation) {
        atomic_store_explicit(&cancellation->cancelled, true, memory_order_relaxed);
    }
    self.linuxCacheRepairInputsCompletion = nil;
    self.linuxCacheRepairCancellation = nil;
    self.linuxCacheRepairInputsGeneration += 1;
    self.linuxCacheRepairInputsResolving = NO;
    self.linuxCacheRepairDownloadStarted = NO;
    self.linuxCacheRepairRetryScheduled = NO;
    self.linuxCacheRepairDownloadFolder = nil;
    if (completion) completion(inputs, error);
}
- (void)scheduleLinuxCacheRepairRetryAfter:(NSTimeInterval)delay {
    if (!self.linuxCacheRepairInputsCompletion ||
        self.shuttingDown ||
        self.linuxCacheRepairRetryScheduled) return;
    const NSUInteger generation = self.linuxCacheRepairInputsGeneration;
    self.linuxCacheRepairRetryScheduled = YES;
    __weak typeof(self) weakSelf = self;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(delay * NSEC_PER_SEC)),
                   dispatch_get_main_queue(), ^{
        FirmwareController *strongSelf = weakSelf;
        if (!strongSelf ||
            strongSelf.linuxCacheRepairInputsGeneration != generation ||
            !strongSelf.linuxCacheRepairInputsCompletion ||
            !strongSelf.started || strongSelf.engineEnded ||
            strongSelf.shuttingDown) return;
        strongSelf.linuxCacheRepairRetryScheduled = NO;
        if (!strongSelf.linuxCacheRepairDownloadStarted) {
            [strongSelf verifyLinuxCacheRepairInputsAllowingDownload:YES];
            return;
        }
        if (UIApplication.sharedApplication.applicationState != UIApplicationStateActive) return;
        IPSWTaskManager *manager = IPSWTaskManager.shared;
        if (manager.restoring || manager.busy || IPSWGenerationManager.shared.busy) return;
        NSURL *expectedFolder = strongSelf.linuxCacheRepairDownloadFolder;
        if (expectedFolder && manager.folder &&
            ![expectedFolder isEqual:manager.folder]) {
            strongSelf.linuxCacheRepairDownloadStarted = NO;
            strongSelf.linuxCacheRepairDownloadFolder = nil;
            [strongSelf verifyLinuxCacheRepairInputsAllowingDownload:YES];
            return;
        }
        if (![manager.record[@"state"] isEqual:@"paused"] ||
            ![manager.record[@"resumeAutomatically"] isEqual:@YES] ||
            [manager.record[@"componentDownloadCanceled"] isEqual:@YES]) return;
        NSMutableDictionary *record = manager.record.mutableCopy;
        NSURL *folder = manager.folder ?: expectedFolder;
        if (!record || !folder) {
            [strongSelf finishLinuxCacheRepairInputs:nil
                error:Failure(@"组件下载已暂停，但找不到可续传的本地目录")];
            return;
        }
        record[@"folder"] = folder;
        strongSelf.status.text = @"系统暂停过组件任务；正在从已保存的分块自动续传…";
        [manager beginComponentDownload:record];
        if (!manager.busy) {
            [strongSelf finishLinuxCacheRepairInputs:nil
                error:Failure(manager.message ?: @"无法继续 Apple exact-three 输入下载")];
        }
    });
}
- (void)verifyLinuxCacheRepairInputsAllowingDownload:(BOOL)allowDownload {
    if (self.shuttingDown) {
        [self finishLinuxCacheRepairInputs:nil
            error:Failure(@"系统正在关机，缓存恢复已取消")];
        return;
    }
    ONFCacheRepairCancellation *cancellation = self.linuxCacheRepairCancellation;
    if (!self.linuxCacheRepairInputsCompletion || !cancellation ||
        self.linuxCacheRepairInputsResolving) return;
    const NSUInteger generation = self.linuxCacheRepairInputsGeneration;
    IPSWTaskManager *manager = IPSWTaskManager.shared;
    if (manager.restoring || manager.busy || IPSWGenerationManager.shared.busy) {
        self.status.text = [NSString stringWithFormat:
            @"正在等待当前固件任务结束，再复核/续传缓存恢复输入…\n%@",
            manager.message ?: @"组件下载或恢复中"];
        [self scheduleLinuxCacheRepairRetryAfter:1.0];
        return;
    }
    self.linuxCacheRepairInputsResolving = YES;
    __weak typeof(self) weakSelf = self;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            __block CFTimeInterval lastStatus = 0;
            NSError *verifyError = nil;
            NSDictionary *verified = ONFKernariumLinuxFindVerifiedAppleInputs(
                ^BOOL {
                    return atomic_load_explicit(&cancellation->cancelled,
                                                memory_order_relaxed);
                },
                ^(NSString *component, uint64_t done, uint64_t total) {
                    const CFTimeInterval now = CACurrentMediaTime();
                    if (now - lastStatus < 0.25 && done < total) return;
                    lastStatus = now;
                    NSString *progress = [NSString stringWithFormat:
                        @"正在复核缓存恢复输入 %@：%@ / %@",
                        component,
                        [NSByteCountFormatter stringFromByteCount:(long long)done
                            countStyle:NSByteCountFormatterCountStyleFile],
                        [NSByteCountFormatter stringFromByteCount:(long long)total
                            countStyle:NSByteCountFormatterCountStyleFile]];
                    dispatch_async(dispatch_get_main_queue(), ^{
                        FirmwareController *controller = weakSelf;
                        if (controller.linuxCacheRepairInputsCompletion &&
                            controller.linuxCacheRepairInputsGeneration == generation &&
                            !controller.shuttingDown)
                            controller.status.text = progress;
                    });
                }, &verifyError);
            dispatch_async(dispatch_get_main_queue(), ^{
                FirmwareController *strongSelf = weakSelf;
                if (!strongSelf) return;
                if (strongSelf.linuxCacheRepairInputsGeneration != generation) return;
                strongSelf.linuxCacheRepairInputsResolving = NO;
                if (!strongSelf.linuxCacheRepairInputsCompletion) return;
                if (strongSelf.shuttingDown) {
                    [strongSelf finishLinuxCacheRepairInputs:nil
                        error:Failure(@"系统正在关机，缓存恢复已取消")];
                    return;
                }
                NSArray<NSDictionary *> *inputs =
                    [verified[@"components"] isKindOfClass:NSArray.class]
                    ? verified[@"components"] : nil;
                if (inputs.count == 3) {
                    [strongSelf finishLinuxCacheRepairInputs:inputs error:nil];
                    return;
                }
                if (!allowDownload) {
                    [strongSelf finishLinuxCacheRepairInputs:nil
                        error:verifyError ?: Failure(@"下载完成，但 exact-three Apple 输入复核失败")];
                    return;
                }
                NSDictionary *downloadRecord = ONFKernariumLinuxCompactDownloadRecord();
                if (!downloadRecord) {
                    [strongSelf finishLinuxCacheRepairInputs:nil
                        error:verifyError ?: Failure(@"未找到可下载的 exact-three Apple 输入记录")];
                    return;
                }
                IPSWTaskManager *taskManager = IPSWTaskManager.shared;
                if (taskManager.restoring || taskManager.busy ||
                    IPSWGenerationManager.shared.busy) {
                    strongSelf.status.text = @"当前固件任务仍在运行；结束后会自动续接缓存恢复。";
                    [strongSelf scheduleLinuxCacheRepairRetryAfter:1.0];
                    return;
                }
                strongSelf.linuxCacheRepairDownloadStarted = YES;
                strongSelf.linuxCacheRepairDownloadFolder = downloadRecord[@"folder"];
                strongSelf.status.text =
                    @"本地 exact-three 输入未通过复核，正在下载/补齐 Apple 三件输入（约 8.25 GB）…";
                [taskManager beginComponentDownload:downloadRecord];
                if (taskManager.busy) {
                    if (!strongSelf.linuxCacheRepairDownloadFolder)
                        strongSelf.linuxCacheRepairDownloadFolder = taskManager.folder;
                } else {
                    [strongSelf finishLinuxCacheRepairInputs:nil
                        error:Failure(taskManager.message ?: @"无法启动 Apple 输入下载")];
                }
            });
        }
    });
}
- (void)inputsDownloadChanged:(NSNotification *)notification {
    (void)notification;
    if (self.linuxCacheRepairInputsCompletion) {
        if (self.shuttingDown) {
            [self finishLinuxCacheRepairInputs:nil
                error:Failure(@"系统正在关机，缓存恢复已取消")];
            return;
        }
        IPSWTaskManager *manager = IPSWTaskManager.shared;
        if (manager.restoring || manager.busy || IPSWGenerationManager.shared.busy) {
            self.status.text = [NSString stringWithFormat:
                @"正在准备缓存恢复所需的 Apple 输入…\n%@",
                manager.message ?: @"组件下载或恢复中"];
            [self scheduleLinuxCacheRepairRetryAfter:1.0];
            return;
        }
        if (self.linuxCacheRepairDownloadStarted) {
            NSURL *expectedFolder = self.linuxCacheRepairDownloadFolder;
            if (expectedFolder && manager.folder &&
                ![expectedFolder isEqual:manager.folder]) {
                self.linuxCacheRepairDownloadStarted = NO;
                self.linuxCacheRepairDownloadFolder = nil;
                [self verifyLinuxCacheRepairInputsAllowingDownload:YES];
                return;
            }
            if ([manager.record[@"state"] isEqual:@"paused"] &&
                [manager.record[@"resumeAutomatically"] isEqual:@YES] &&
                ![manager.record[@"componentDownloadCanceled"] isEqual:@YES]) {
                if (UIApplication.sharedApplication.applicationState == UIApplicationStateActive) {
                    self.status.text = @"组件任务被系统暂停；正在从已保存的分块自动续传…";
                    [self scheduleLinuxCacheRepairRetryAfter:1.0];
                } else {
                    self.status.text = @"后台组件任务被系统暂停；返回应用或获得后台调度后自动续传…";
                }
                return;
            }
            if ([manager.record[@"state"] isEqual:@"extracted"]) {
                self.status.text = @"本地 IPSW 正在转入组件暂存；等待 exact-three 阶段完成…";
                const NSUInteger generation = self.linuxCacheRepairInputsGeneration;
                dispatch_async(dispatch_get_main_queue(), ^{
                    if (!self.linuxCacheRepairInputsCompletion ||
                        self.linuxCacheRepairInputsGeneration != generation) return;
                    self.linuxCacheRepairDownloadStarted = NO;
                    self.linuxCacheRepairDownloadFolder = nil;
                    [self verifyLinuxCacheRepairInputsAllowingDownload:YES];
                });
                return;
            }
            BOOL downloaded = [manager.record[@"componentPlan"]
                                   isEqual:ONFKernariumLinuxCompactComponentPlan] &&
                [manager.record[@"state"] isEqual:@"components-downloaded"] &&
                !IPSWRecordedComponentError(manager.record) &&
                ![manager.record[@"componentDownloadCanceled"] isEqual:@YES];
            if (!downloaded) {
                NSString *message = manager.record[@"componentDownloadError"] ?:
                    manager.message ?: @"Apple exact-three 输入下载未完成";
                [self finishLinuxCacheRepairInputs:nil error:Failure(message)];
                return;
            }
            self.linuxCacheRepairDownloadStarted = NO;
            self.linuxCacheRepairDownloadFolder = nil;
            [self verifyLinuxCacheRepairInputsAllowingDownload:NO];
            return;
        }
        [self verifyLinuxCacheRepairInputsAllowingDownload:YES];
        return;
    }
    if (!self.linuxWaitingForInputDownload) return;
    IPSWTaskManager *manager = IPSWTaskManager.shared;
    NSURL *expectedFolder = self.linuxPendingDownloadFolder;
    if (manager.restoring) {
        self.status.text = [NSString stringWithFormat:@"正在准备 compact Apple 三件输入（约 8.25 GB）…\n%@",
                            manager.message ?: @"恢复下载任务"];
        return;
    }
    if (manager.busy) {
        if (expectedFolder && manager.folder &&
            ![expectedFolder isEqual:manager.folder]) return;
        self.status.text = [NSString stringWithFormat:@"正在准备 compact Apple 三件输入（约 8.25 GB）…\n%@",
                            manager.message ?: @"读取清单并续传"];
        return;
    }
    if (expectedFolder) {
        if (!manager.folder || ![expectedFolder isEqual:manager.folder]) return;
    } else if (![manager.record[@"componentPlan"]
                 isEqual:ONFKernariumLinuxCompactComponentPlan]) {
        return;
    }
    self.linuxWaitingForInputDownload = NO;
    NSURL *folder = self.linuxPendingInputsFolder;
    self.linuxPendingInputsFolder = nil;
    self.linuxPendingDownloadFolder = nil;
    BOOL downloaded = [manager.record[@"componentPlan"]
                           isEqual:ONFKernariumLinuxCompactComponentPlan] &&
        [manager.record[@"state"] isEqual:@"components-downloaded"] &&
        !IPSWRecordedComponentError(manager.record) &&
        ![manager.record[@"componentDownloadCanceled"] isEqual:@YES];
    if (downloaded && folder) {
        [self start:folder];
    } else if (folder) {
        __weak typeof(self) weakSelf = self;
        dispatch_async(dispatch_get_main_queue(), ^{
            FirmwareController *strongSelf = weakSelf;
            if (!strongSelf || strongSelf.started || strongSelf.importingFirmware ||
                strongSelf.linuxVerificationFolder) return;
            strongSelf.status.text = @"compact Apple 输入下载未完成；点击对应设备可续传，已下载数据保留。";
        });
    }
}
#endif
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
- (void)kernariumLinuxProvisioningPhase:(ONFKernariumLinuxProvisioningPhase)phase
                                 message:(NSString *)message
                                    done:(uint64_t)done
                                   total:(uint64_t)total {
    (void)done; (void)total;
    if (!self.started || self.engineEnded) return;
    self.status.text = message;
    if (phase == ONFKernariumLinuxProvisioningPhaseNeedsCacheRepairInputs) {
        return;
    }
    if (phase == ONFKernariumLinuxProvisioningPhaseFailed) {
        fprintf(stderr, "[KERNARIUM-LINUX-PROVISION] %s\n", message.UTF8String);
    }
}
- (void)kernariumLinuxCacheRepairInputsRequired:
    (ONFKernariumLinuxCacheRepairInputsCompletion)completion {
    if (!completion) return;
    if (!self.started || self.engineEnded || self.shuttingDown) {
        completion(nil, Failure(@"Linux 客体未在运行，无法继续缓存恢复"));
        return;
    }
    if (self.linuxCacheRepairInputsCompletion) {
        completion(nil, Failure(@"已有缓存恢复请求正在处理"));
        return;
    }
    self.linuxCacheRepairInputsGeneration += 1;
    self.linuxCacheRepairDownloadStarted = NO;
    self.linuxCacheRepairRetryScheduled = NO;
    self.linuxCacheRepairDownloadFolder = nil;
    self.linuxCacheRepairCancellation = [ONFCacheRepairCancellation new];
    self.linuxCacheRepairInputsCompletion = [completion copy];
    self.status.text = @"客体已保持运行；正在复核或获取 exact-three Apple 输入，并通过当前 27043 连接续传…";
    [self verifyLinuxCacheRepairInputsAllowingDownload:YES];
}
#endif
- (void)engineStopped:(NSNotification *)notification {
    if (!self.started || self.engineEnded) return;
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    [self finishLinuxCacheRepairInputs:nil
        error:Failure(@"Linux 客体已停止，缓存恢复输入请求已结束")];
#endif
    self.engineEnded = YES; self.installer.canceled = YES;
    self.modernJITRequestPending = NO; self.modernJITReady = NO;
    self.pausedForBackground = NO;
    self.backgroundAt = 0;
    [self.displayLink invalidate]; self.displayLink = nil;
    [self.skin releaseButtons]; [self.guest releaseTouches];
    self.guest.guestBackend = nil;
    self.skin.hidden = YES; self.homeScroll.hidden = NO; self.navigationItem.titleView = nil; self.title = @"OldNew 固件";
    self.navigationItem.largeTitleDisplayMode = UINavigationItemLargeTitleDisplayModeAutomatic;
    id result = notification.object;
    NSString *reason = ONFHostRuntimeStopDetail(result);
    NSString *runtimeBackend = self.guestBackendName ?: @"arm32-legacy";
    NSString *runtimeRunID = self.runtimeRunID ?: NSUUID.UUID.UUIDString;
    const BOOL canRetry = [self.guestBackend respondsToSelector:@selector(canRetryLaunchInProcess)] &&
        [self.guestBackend canRetryLaunchInProcess];
    self.status.text = [NSString stringWithFormat:
        @"引擎已停止：%@\n本次运行编号：%@。日志与停止收据保存在运行日志导出中。",
        reason.length ? reason : @"未报告退出原因", runtimeRunID];
    fprintf(stderr, "[HOST-VM-STOPPED] backend=%s run-id=%s status=%s\n",
        runtimeBackend.UTF8String, runtimeRunID.UTF8String,
        [notification.object description].UTF8String ?: "(none)");
    NSMutableDictionary *receipt = [@{
        @"backend": runtimeBackend,
        @"run_id": runtimeRunID,
        @"result": [notification.object description] ?: @"(none)",
        @"message": reason ?: @"未报告退出原因",
        @"stopped_at": [[NSISO8601DateFormatter new] stringFromDate:NSDate.date],
    } mutableCopy];
    if ([result isKindOfClass:NSError.class]) {
        NSError *stopError = result;
        if ([stopError.domain isEqualToString:ONFIDroidmonyErrorDomain]) {
            if (stopError.code == ONFIDroidmonyJITErrorCode)
                self.lastIDroidmonyJITFailure = stopError.localizedDescription;
            receipt[ONFIDroidmonyRawExitStatusKey] = stopError.userInfo[ONFIDroidmonyRawExitStatusKey];
            receipt[ONFIDroidmonyHostStopRequestedKey] = stopError.userInfo[ONFIDroidmonyHostStopRequestedKey];
            NSString *guestStopReason = stopError.userInfo[ONFIDroidmonyGuestStopReasonKey];
            if ([guestStopReason isKindOfClass:NSString.class])
                receipt[ONFIDroidmonyGuestStopReasonKey] = guestStopReason;
        }
    }
    NSURL *receiptURL = [LaunchMarker().URLByDeletingLastPathComponent
        URLByAppendingPathComponent:@"Firmware-last-runtime-stop.txt"];
    NSError *receiptError = nil;
    NSData *receiptData = [NSJSONSerialization dataWithJSONObject:receipt
        options:NSJSONWritingPrettyPrinted error:&receiptError];
    BOOL receiptSaved = receiptData && [receiptData writeToURL:receiptURL
        options:NSDataWritingAtomic error:&receiptError];
    fprintf(stderr, "[HOST-STOP-RECEIPT] backend=%s run-id=%s saved=%d error=%s\n",
        runtimeBackend.UTF8String, runtimeRunID.UTF8String, receiptSaved,
        receiptError.localizedDescription.UTF8String ?: "none");
    NSError *markerError = nil;
    BOOL markerExists = [NSFileManager.defaultManager fileExistsAtPath:LaunchMarker().path];
    BOOL markerCleared = receiptSaved && (!markerExists || [NSFileManager.defaultManager
        removeItemAtURL:LaunchMarker() error:&markerError]);
    BOOL stopFinalized = receiptSaved && markerCleared;
    fprintf(stderr, "[HOST-RUNTIME-STOP-FINALIZED] backend=%s run-id=%s receipt-saved=%d launch-marker-cleared=%d finalized=%d error=%s\n",
        runtimeBackend.UTF8String, runtimeRunID.UTF8String, receiptSaved, markerCleared, stopFinalized,
        markerError.localizedDescription.UTF8String ?: "none");
    fflush(stderr);
    if (!receiptSaved) {
        self.status.text = [NSString stringWithFormat:
            @"%@\n停止收据保存失败，主日志仍保留本次结果。",
            reason.length ? reason : @"未报告退出原因"];
    }
    if (canRetry && stopFinalized) {
        [self.skin removeFromSuperview];
        self.skin = nil;
        self.guest = nil;
        self.guestBackend = nil;
        self.started = NO;
        self.status.text = [self.status.text stringByAppendingString:@"\n可从设备列表手动重试；不会自动重启。"];
    }
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    self.navigationItem.rightBarButtonItems = canRetry && stopFinalized
        ? @[self.importButton, self.logButton, self.settingsButton]
        : @[self.logButton, self.settingsButton];
#else
    self.navigationItem.rightBarButtonItems = @[self.logButton];
#endif
    self.navigationItem.leftBarButtonItem = nil;
    UIApplication.sharedApplication.idleTimerDisabled = NO;
}
- (void)memoryWarning:(NSNotification *)notification {
    fprintf(stderr, "[HOST-MEMORY-WARNING] vm-ready=%d serial=%llu\n", [self guestReady], (unsigned long long)self.serial);
    fflush(stderr);
}
- (void)refresh {
    if ((self.started && !self.poweredOff) || self.importingFirmware || self.linuxVerificationFolder) return;
    for (UIView *view in self.list.arrangedSubviews.copy) if (view != self.status) [view removeFromSuperview];
    self.status.text = self.poweredOff ? @"系统已关机，点击原设备即可再次启动。" : @"让旧时光，在新设备上继续。";
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    if (ONFBundledKernariumLinuxRegistrationActive()) {
        self.status.text = @"正在自动注册内置底层 Linux（EROFS 引导层 32–128 MiB，无需导入 rootfs）…";
    }
#endif
    __weak typeof(self) weakSelf = self;
    [self.list addArrangedSubview:FirmwareCard(@"iPhoneOS · iOS", @"固件库 · 下载、导入与运行", @"iphone.gen1", UIColor.systemIndigoColor,
        ^{ [weakSelf showDownloads]; })];
    [self.list addArrangedSubview:FirmwareHeading(@"我的设备")];
    NSArray<NSURL *> *items = [[NSFileManager defaultManager] contentsOfDirectoryAtURL:Library()
        includingPropertiesForKeys:nil options:NSDirectoryEnumerationSkipsHiddenFiles error:nil];
    NSDictionary *bundledLinuxManifest = nil;
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    for (NSURL *folder in items) {
        if (!ONFIsBundledKernariumLinuxFolder(folder)) continue;
        bundledLinuxManifest = Validate(folder, nil);
        break;
    }
#endif
    NSUInteger devices = 0;
    NSUInteger supersededLinuxPackages = 0;
    for (NSURL *folder in items) {
        NSError *error = nil;
        NSDictionary *manifest = Validate(folder, &error);
        if (!manifest) continue;
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
        if (ONFIsSupersededCompactLinuxPackage(folder, manifest,
                                               bundledLinuxManifest)) {
            supersededLinuxPackages++;
            continue;
        }
#endif
        devices++;
        NSString *subtitle = @"已准备 · 轻点启动";
        UIColor *accent = UIColor.systemBlueColor;
        BOOL admissionClosed = ONFModernLaunchAdmissionClosed(manifest);
        if (admissionClosed) {
            subtitle = @"Apple 启动授权尚未验证 · 启动已关闭";
            accent = UIColor.systemOrangeColor;
        } else if ([manifest[@"format"] isEqual:@4]) {
            subtitle = [manifest[@"packageMode"] isEqual:@"compact-image-boot"]
                ? @"内置 EROFS 引导层 · Apple 三件 8.25 GB · 已跳过固件验签 · 启动待验证"
                : @"可选外置诊断包 · 已跳过固件验签 · 启动待验证";
            subtitle = [subtitle stringByAppendingString:
                ONFKernariumLinuxPackageFingerprint(manifest)];
            accent = UIColor.systemOrangeColor;
        } else if ([manifest[@"format"] isEqual:@2]) {
            subtitle = @"客体镜像已导入 · 系统启动尚未验证";
            accent = UIColor.systemOrangeColor;
        }
        void (^launch)(void) = nil;
        if (!admissionClosed) launch = ^{ [weakSelf start:folder]; };
        [self.list addArrangedSubview:FirmwareCard(manifest[@"name"] ?: folder.lastPathComponent,
            subtitle, admissionClosed ? @"lock.shield" : @"play.rectangle.fill", accent, launch)];
    }
    if (!devices) {
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
        if (ONFBundledKernariumLinuxRegistrationActive()) {
            [self.list addArrangedSubview:FirmwareCard(@"正在注册内置底层 Linux",
                @"自动校验紧凑 EROFS（32–128 MiB）；无需导入 rootfs",
                @"internaldrive.fill", UIColor.systemTealColor, nil)];
        } else
#endif
        {
            [self.list addArrangedSubview:FirmwareCard(@"添加第一个设备", @"导入已准备的固件文件夹", @"plus", UIColor.systemBlueColor,
                ^{ [weakSelf importFolder]; })];
        }
    }
    [self.list addArrangedSubview:FirmwareHeading(@"资源与工具")];
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    if (supersededLinuxPackages) {
        [self.list addArrangedSubview:FirmwareCard(@"旧外置 Linux 紧凑包已停用",
            [NSString stringWithFormat:@"%lu 个与内置包同设备、同构建的旧导入包不会出现在启动列表。",
             (unsigned long)supersededLinuxPackages],
            @"archivebox", UIColor.systemGrayColor, nil)];
    }
    [self.list addArrangedSubview:FirmwareCard(@"底层 Linux 空间占用",
        @"内置 EROFS 32–128 MiB · Apple 三件 8.25 GB · 首次准备占用数十 GiB（实际首次准备峰值待真机测量） · 48 GiB 数据盘按需稀疏增长",
        @"internaldrive", UIColor.systemTealColor, nil)];
#endif
    NSUInteger resources = IPSWRecords().count;
    [self.list addArrangedSubview:FirmwareCard(@"下载固件", [NSString stringWithFormat:@"苹果官方下载 · %lu 项资源", (unsigned long)resources],
        @"arrow.down.circle.fill", UIColor.systemTealColor, ^{ [weakSelf showDownloads]; })];
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    [self.list addArrangedSubview:FirmwareCard(@"导入底层 Linux（可选）",
        @"正常启动无需导入 · 仅外置回退/诊断时使用；支持紧凑 EROFS 或完整 prepared 包（约 28 GB+）",
        @"internaldrive.fill", UIColor.systemGreenColor, ^{ [weakSelf importLinuxFolder]; })];
#endif
    [self.list addArrangedSubview:FirmwareCard(@"运行日志", @"实时查看 · 导出完整日志", @"doc.text.magnifyingglass", UIColor.systemPurpleColor,
        ^{ [weakSelf showLogs]; })];
    NSData *buildData = [NSData dataWithContentsOfURL:[NSBundle.mainBundle URLForResource:@"build" withExtension:@"json"]];
    id receipt = buildData ? [NSJSONSerialization JSONObjectWithData:buildData options:0 error:nil] : nil;
    if (![receipt isKindOfClass:NSDictionary.class]) receipt = @{};
    NSString *source = receipt[@"source_commit"] ?: @"unknown";
    UILabel *version = [UILabel new]; version.font = [UIFont preferredFontForTextStyle:UIFontTextStyleFootnote];
    version.textColor = UIColor.secondaryLabelColor;
    version.text = [NSString stringWithFormat:@"构建 %@ · %@",[NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleVersion"],
        [source substringToIndex:MIN((NSUInteger)7,source.length)]];
    [self.list addArrangedSubview:version];
}
- (void)importFolder {
    if (self.started || self.importingFirmware || self.linuxVerificationFolder) return;
    self.linuxPicker = NO;
    // LiveContainer/FileImportFix hooks the modern asCopy initializer and may
    // force asCopy=YES. UIKit throws for folder imports in that mode, even if
    // the caller supplied NO. The legacy open-in-place initializer has no
    // asCopy argument and keeps folder selection compatible with that hook.
    UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc]
        initWithDocumentTypes:@[UTTypeFolder.identifier] inMode:UIDocumentPickerModeOpen];
    picker.delegate = self;
    [self presentViewController:picker animated:YES completion:nil];
}
- (void)importLinuxFolder {
    if (self.started || self.importingFirmware || self.linuxVerificationFolder) return;
    self.linuxPicker = YES;
    UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc]
        initWithDocumentTypes:@[UTTypeFolder.identifier] inMode:UIDocumentPickerModeOpen];
    picker.delegate = self;
    [self presentViewController:picker animated:YES completion:nil];
}
- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    const BOOL requireLinux = self.linuxPicker;
    self.linuxPicker = NO;
    NSURL *source = urls.firstObject;
    if (self.ipaPicker) { self.ipaPicker = NO; if (source) [self installIPA:source]; return; }
    if (!source || self.started || self.importingFirmware || self.linuxVerificationFolder) return;
    self.importingFirmware = YES;
    self.status.text = @"正在复制固件，请保持应用打开…";
    self.importButton.enabled = NO;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
        @autoreleasepool {
            BOOL access = [source startAccessingSecurityScopedResource];
            __block NSError *error = nil;
            NSURL *staging = [Library() URLByAppendingPathComponent:[@".import-" stringByAppendingString:NSUUID.UUID.UUIDString]];
            NSFileCoordinator *coordinator = [[NSFileCoordinator alloc] initWithFilePresenter:nil];
            [coordinator coordinateReadingItemAtURL:source options:0 error:&error byAccessor:^(NSURL *readable) {
                // Reject links throughout the tree before copying; QEMU writes NAND/NOR.
                NSDirectoryEnumerator *entries = [[NSFileManager defaultManager] enumeratorAtURL:readable
                    includingPropertiesForKeys:@[NSURLIsSymbolicLinkKey] options:0
                    errorHandler:^BOOL(NSURL *url, NSError *problem) { error = problem; return NO; }];
                for (NSURL *entry in entries) {
                    NSNumber *link = nil;
                    if (![entry getResourceValue:&link forKey:NSURLIsSymbolicLinkKey error:&error] || link.boolValue) {
                        if (!error) error = Failure(@"固件包含符号链接，导入已取消"); break;
                    }
                }
                if (!error) {
                    if ([[NSFileManager defaultManager] fileExistsAtPath:[readable URLByAppendingPathComponent:@"index.json"].path]) {
                        RestoreArchive(readable, staging, &error);
                    } else {
                        NSDictionary *sourceManifest = Validate(readable, &error);
                        if (sourceManifest && requireLinux && ![sourceManifest[@"format"] isEqual:@4]) {
                            error = Failure(@"所选文件夹不是底层 Linux 包（format 4）");
                        }
                        if (!error) {
                            [[NSFileManager defaultManager] copyItemAtURL:readable toURL:staging error:&error];
                        }
                    }
                }
                if (!error) {
                    NSDictionary *stagedManifest = Validate(staging, &error);
                    if (stagedManifest && requireLinux && ![stagedManifest[@"format"] isEqual:@4]) {
                        error = Failure(@"所选文件夹不是底层 Linux 包（format 4）");
                    } else if (stagedManifest && [stagedManifest[@"format"] isEqual:@4]) {
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
                        const BOOL compact =
                            [stagedManifest[@"packageMode"] isEqual:@"compact-image-boot"];
                        dispatch_async(dispatch_get_main_queue(), ^{
                            if (!self.started) self.status.text = compact
                                ? @"正在校验外置紧凑 EROFS（32–128 MiB），请保持应用打开…"
                                : @"正在校验可选外置诊断 rootfs 并准备稀疏 overlay（约 28 GB+），请保持应用打开…";
                        });
                        stagedManifest = ONFKernariumLinuxVerifyPackage(stagedManifest, &error);
                        if (!stagedManifest && !error) {
                            error = Failure(@"Linux rootfs 完整性校验失败");
                        }
#endif
                    }
                    if (!error && Validate(staging, &error)) {
                        NSURL *destination = [Library() URLByAppendingPathComponent:NSUUID.UUID.UUIDString];
                        [[NSFileManager defaultManager] moveItemAtURL:staging toURL:destination error:&error];
                    }
                }
            }];
            [[NSFileManager defaultManager] removeItemAtURL:staging error:nil];
            if (access) [source stopAccessingSecurityScopedResource];
            dispatch_async(dispatch_get_main_queue(), ^{
                self.importingFirmware = NO;
                self.importButton.enabled = YES;
                [self refresh];
                if (error) [self error:error];
            });
        }
    });
}
- (BOOL)guestReady {
    return self.guestBackend ? self.guestBackend.isRunning : qemu_ios_ui_ready();
}
- (void)start:(NSURL *)folder {
    if (IPSWGenerationManager.shared.busy) { [self error:Failure(@"正在准备设备，请等待生成结束")]; return; }
    if (self.importingFirmware) { [self error:Failure(@"正在导入固件，请等待导入完成")]; return; }
    if (self.linuxWaitingForInputDownload) {
        self.status.text = @"正在准备 compact Apple 三件输入；完成后会自动继续。";
        return;
    }
    if (self.started) {
        if (self.guestBackend && self.engineEnded) {
            [self error:Failure(@"AArch64 引擎已停止。请完全重开宿主后再启动；镜像已保留。")];
            return;
        } else if (self.poweredOff && !self.engineEnded && [folder isEqual:self.activeFolder] && !self.guestBackend) {
            onios_set_host_foreground(true);
            if (!onios_power_on()) { [self error:Failure(@"设备暂时无法再次上电，请稍后重试")]; return; }
            self.restarting = YES; self.poweredOff = NO; self.paused = NO; self.serial = 0;
            self.homeScroll.hidden = YES; self.skin.hidden = NO;
            self.shutdownButton.enabled = self.pauseButton.enabled = YES;
            self.shutdownButton.title = @"关机"; [self runtimeChrome];
            self.guest.layer.contents = nil;
            [@"Power-on requested for retained device\n" writeToURL:LaunchMarker() atomically:YES encoding:NSUTF8StringEncoding error:nil];
            UIApplication.sharedApplication.idleTimerDisabled = YES;
            self.displayLink = [CADisplayLink displayLinkWithTarget:self selector:@selector(frame)];
            [self.displayLink addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];
            return;
        } else {
            [self error:Failure(self.poweredOff ? @"当前引擎保留的是另一台设备。切换设备仍需重开宿主；原设备可以直接再次启动。" : @"当前引擎已经运行；若已异常退出，需要重开宿主。正常关机后可直接再次启动原设备。")];
            return;
        }
    }
    if (self.linuxVerificationFolder) {
        if ([folder isEqual:self.linuxVerificationFolder]) return;
        [self error:Failure(@"正在校验另一个底层 Linux 包，请稍候")];
        return;
    }
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    if (ONFBundledKernariumLinuxRegistrationActive() &&
        ONFIsBundledKernariumLinuxFolder(folder)) {
        self.status.text = @"正在更新内置底层 Linux 引导层，请稍候再次点击…";
        return;
    }
#endif
    NSError *error = nil;
    NSDictionary *manifest = Validate(folder, &error);
    if (!manifest) {
        self.verifiedLinuxManifest = nil;
        self.verifiedLinuxManifestFolder = nil;
        [self error:error];
        return;
    }
    BOOL modern = [manifest[@"format"] isEqual:@2] || [manifest[@"format"] isEqual:@3];
    BOOL compactLinux = [manifest[@"packageMode"] isEqual:@"compact-image-boot"];
    BOOL usingPreparedLinuxDataDisk = NO;
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    BOOL linuxUserspace = [manifest[@"format"] isEqual:@4];
    const BOOL idroidmonyLinux = linuxUserspace &&
        [manifest[@"linuxRuntime"] isEqual:@"idroidmony-jit"];
    if (!linuxUserspace) {
        self.verifiedLinuxManifest = nil;
        self.verifiedLinuxManifestFolder = nil;
    }
    if (linuxUserspace) {
        NSDictionary *verified = self.verifiedLinuxManifestFolder &&
            [self.verifiedLinuxManifestFolder isEqual:folder]
            ? self.verifiedLinuxManifest : nil;
        if (verified) {
            manifest = verified;
        } else {
            self.verifiedLinuxManifest = nil;
            self.verifiedLinuxManifestFolder = nil;
            self.linuxVerificationFolder = folder;
            self.importButton.enabled = NO;
            self.status.text = compactLinux
                ? @"正在校验紧凑 EROFS 镜像（约 32–128 MiB），请保持应用打开…"
                : @"正在校验外置 Linux rootfs 完整性（约 28 GB+），请保持应用打开…";
            __weak typeof(self) weakSelf = self;
            dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
                @autoreleasepool {
                    NSError *verifyError = nil;
                    NSDictionary *verifiedManifest =
                        ONFKernariumLinuxVerifyPackage(manifest, &verifyError);
                    dispatch_async(dispatch_get_main_queue(), ^{
                        FirmwareController *strongSelf = weakSelf;
                        if (!strongSelf) return;
                        strongSelf.linuxVerificationFolder = nil;
                        strongSelf.importButton.enabled = YES;
                        if (!verifiedManifest) {
                            strongSelf.verifiedLinuxManifest = nil;
                            strongSelf.verifiedLinuxManifestFolder = nil;
                            strongSelf.status.text = compactLinux
                                ? @"紧凑 EROFS 完整性校验失败，未启动。" : @"Linux rootfs 完整性校验失败，未启动。";
                            [strongSelf error:verifyError ?: Failure(@"Linux rootfs 完整性校验失败")];
                            return;
                        }
                        strongSelf.verifiedLinuxManifest = verifiedManifest;
                        strongSelf.verifiedLinuxManifestFolder = folder;
                        [strongSelf start:folder];
                    });
                }
            });
            return;
        }
        if ([manifest[@"_onfLinuxImageBoot"] isEqual:@YES] &&
            !self.verifiedLinuxAppleInputs.count) {
            if (ONFKernariumLinuxDataDiskIsPrepared(
                    manifest[@"_onfLinuxDataDiskURL"],
                    [manifest[@"_onfLinuxDataDiskGiB"] unsignedIntValue])) {
                usingPreparedLinuxDataDisk = YES;
                self.status.text =
                    @"数据盘已准备，跳过 8.25 GB Apple 输入复核，直接启动底层 Linux…";
            } else {
                self.linuxVerificationFolder = folder;
                self.importButton.enabled = NO;
                self.status.text = @"正在复核 iPhone XR / 22H401 Apple 三件输入（8.25 GB），请保持应用打开…";
                __weak typeof(self) weakSelf = self;
                dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
                    @autoreleasepool {
                        __block CFTimeInterval lastStatus = 0;
                        NSError *inputError = nil;
                        NSDictionary *verifiedInputs = ONFKernariumLinuxFindVerifiedAppleInputs(
                            ^BOOL { return NO; },
                            ^(NSString *component, uint64_t done, uint64_t total) {
                                const CFTimeInterval now = CACurrentMediaTime();
                                if (now - lastStatus < 0.25 && done < total) return;
                                lastStatus = now;
                                NSString *progress = [NSString stringWithFormat:
                                    @"正在复核 Apple 输入 %@：%@ / %@",
                                    component,
                                    [NSByteCountFormatter stringFromByteCount:(long long)done
                                        countStyle:NSByteCountFormatterCountStyleFile],
                                    [NSByteCountFormatter stringFromByteCount:(long long)total
                                        countStyle:NSByteCountFormatterCountStyleFile]];
                                dispatch_async(dispatch_get_main_queue(), ^{
                                    FirmwareController *controller = weakSelf;
                                    if (controller.linuxVerificationFolder) controller.status.text = progress;
                                });
                            }, &inputError);
                        dispatch_async(dispatch_get_main_queue(), ^{
                            FirmwareController *strongSelf = weakSelf;
                            if (!strongSelf) return;
                            strongSelf.linuxVerificationFolder = nil;
                            strongSelf.importButton.enabled = YES;
                            if (verifiedInputs) {
                                strongSelf.verifiedLinuxAppleInputs = verifiedInputs[@"components"];
                                [strongSelf start:folder];
                                return;
                            }
                            NSDictionary *downloadRecord = ONFKernariumLinuxCompactDownloadRecord();
                            if (!downloadRecord) {
                                strongSelf.status.text = @"未找到可下载的 exact-three Apple 输入记录。";
                                [strongSelf error:inputError ?: Failure(@"缺少 compact Apple 输入记录")];
                                return;
                            }
                            if (IPSWTaskManager.shared.busy || IPSWTaskManager.shared.restoring) {
                                strongSelf.status.text = @"当前有固件下载占用；请稍后点击设备卡片继续。";
                                return;
                            }
                            strongSelf.linuxPendingInputsFolder = folder;
                            strongSelf.linuxWaitingForInputDownload = YES;
                            strongSelf.linuxPendingDownloadFolder = downloadRecord[@"folder"];
                            strongSelf.status.text =
                                @"正在后台获取 exact-three Apple 输入（约 8.25 GB，不会混用完整 19 项缓存）…";
                            [IPSWTaskManager.shared beginComponentDownload:downloadRecord];
                            if (IPSWTaskManager.shared.busy &&
                                !strongSelf.linuxPendingDownloadFolder) {
                                strongSelf.linuxPendingDownloadFolder = IPSWTaskManager.shared.folder;
                            } else if (!IPSWTaskManager.shared.busy) {
                                strongSelf.linuxWaitingForInputDownload = NO;
                                strongSelf.linuxPendingInputsFolder = nil;
                                strongSelf.linuxPendingDownloadFolder = nil;
                                strongSelf.status.text = @"无法启动 Apple 输入下载；请检查内置下载记录。";
                            }
                        });
                    }
                });
                return;
            }
        }
    }
#else
    BOOL linuxUserspace = NO;
    const BOOL idroidmonyLinux = NO;
#endif
    if (linuxUserspace) {
        self.guestBackendName = idroidmonyLinux
            ? @"iDroidmony JIT Linux + iDroid ikernel"
            : @"Kernarium Linux + ikernel";
    } else {
        self.guestBackendName = modern ? ONFModernBackendName(manifest) : nil;
    }
    BOOL prepared = !modern && !linuxUserspace && PreparationOwnsDevice(folder);
    if (!prepared && atomic_load(&FirmwareEngineClaimed)) {
        [self error:Failure(@"当前进程保留了另一台设备，请重开宿主切换；镜像已保留。")]; return;
    }

    NSMutableArray<NSString *> *arguments = nil;
    NSDictionary *profile = nil;
    NSString *machine = manifest[@"machine"];
    if (modern) {
        arguments = [ONFModernArguments(folder, manifest, &error) mutableCopy];
        if (!arguments) { [self error:error ?: Failure(@"无法生成 AArch64 QEMU 参数")]; return; }
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    } else if (linuxUserspace) {
        // The generic Linux runtime is started by its native backend below.
        // No QEMU arguments or Android boot fields are involved. The native
        // Kernarium backend still requests StikDebug before preparing JIT.
        arguments = [NSMutableArray array];
        machine = @"iPhone11,8";
#endif
    } else {
        if (onios_interpreter() != 1) { [self error:Failure(@"解释执行引擎校验失败")]; return; }
        unsigned codecs = onios_codec_mask();
        fprintf(stderr, "[FIRMWARE-PREFLIGHT] interpreter=1 codecs=%u required-codecs=31 tb-size-mib=64\n", codecs);
        if (codecs != 31) { [self error:Failure(@"媒体解码组件不完整，无法启动此固件")]; return; }
        profile = FirmwareBootProfile(folder, manifest, &error);
        if (!profile) { [self error:error]; return; }
        machine = FirmwareMachine(folder, manifest, profile);
        fprintf(stderr, "[FIRMWARE-BOOT-PROFILE] source=%s arguments=%s nor=persistent-instance\n",
                [profile[@"source"] UTF8String], [profile[@"arguments"] UTF8String]);
        arguments = [NSMutableArray arrayWithObject:@"OldNewFirmware"];
        for (NSString *property in profile[@"globals"] ?: @[]) {
            [arguments addObjectsFromArray:@[@"-global", property]];
        }
        [arguments addObjectsFromArray:@[@"-M", machine, @"-accel", @"tcg,thread=multi,tb-size=64",
            @"-display", @"none", @"-monitor", @"none", @"-serial", @"stdio",
            @"-audio", @"driver=none", @"-nic", @"none", @"-no-shutdown",
            @"-trace", @"enable=ipod_touch_fmss_stats_log"]];
    }

    BOOL debuggerAttached = NO;
#if TARGET_OS_SIMULATOR
    // Simulator's signed process is granted executable-memory access by the
    // simulator host and does not use StikDebug or the device trap protocol.
    debuggerAttached = modern || linuxUserspace;
#else
    NSString *linuxJITName = idroidmonyLinux
        ? @"iDroidmony JIT" : @"Kernarium Linux JIT";
    if ((modern || linuxUserspace) && !self.modernDebuggerAttachedForLaunch) {
        self.modernJITRequestPending = YES;
        if (!self.stikDebugHandshake) self.stikDebugHandshake = [ONFStikDebugHandshake new];
        self.status.text = ONFStikDebugSupportsURL()
            ? (linuxUserspace ? [NSString stringWithFormat:
                    @"正在请求 StikDebug，为 %@ / iDroid 准备…", linuxJITName]
                              : @"正在请求 StikDebug 附加…")
            : @"iOS 16–17.3：等待 AltJIT/外部调试器附加…";
        [self.stikDebugHandshake requestJITWithCompletion:^(BOOL attached, NSError *jitError) {
            if (!attached) {
                self.modernJITRequestPending = NO;
                self.status.text = jitError.localizedDescription ?: @"StikDebug 请求失败";
                [self error:jitError ?: Failure(@"StikDebug 未附加到宿主进程")];
                return;
            }
            self.modernDebuggerAttachedForLaunch = YES;
            self.modernJITRequestPending = YES;
            self.status.text = modern
                ? @"StikDebug 已附加，正在准备 QEMU 原生 TCG 区域…"
                : [NSString stringWithFormat:
                    @"StikDebug 已附加，正在准备 %@ 区域…", linuxJITName];
            [self start:folder];
        }];
        return;
    }
    debuggerAttached = (modern || linuxUserspace) && self.modernDebuggerAttachedForLaunch &&
        ONFStikDebugDebuggerAttached();
#endif
    if ((modern || linuxUserspace) && !debuggerAttached) {
        self.modernDebuggerAttachedForLaunch = NO;
        self.modernJITRequestPending = NO;
        [self error:Failure(linuxUserspace
            ? [NSString stringWithFormat:
                @"StikDebug 调试器已脱离，%@ 尚未准备", linuxJITName]
            : @"StikDebug 调试器已脱离，QEMU 尚未启动")];
        return;
    }
    if (modern || linuxUserspace) self.modernDebuggerAttachedForLaunch = NO;

    self.runtimeRunID = NSUUID.UUID.UUIDString;
    NSString *launchDetails = [NSString stringWithFormat:@"run-id=%@\n%@", self.runtimeRunID,
        [arguments componentsJoinedByString:@"\n"]];
    [launchDetails writeToURL:LaunchMarker() atomically:YES encoding:NSUTF8StringEncoding error:nil];
    fprintf(stderr, "[FIRMWARE-ARGS backend=%s run-id=%s]\n%s\n",
            (modern || linuxUserspace) ? self.guestBackendName.UTF8String : "arm32-legacy",
            self.runtimeRunID.UTF8String ?: "none",
            [arguments componentsJoinedByString:@"\n"].UTF8String); fflush(stderr);

    self.started = YES; self.engineEnded = NO; self.shuttingDown = NO; self.poweredOff = NO; self.paused = NO;
    self.pausedForBackground = NO;
    self.lastIDroidmonyJITFailure = nil;
    self.modernJITReady = NO;
    self.activeFolder = folder; self.serial = 0;
    self.guestVersion = [manifest[@"osVersion"] isKindOfClass:NSString.class] ? manifest[@"osVersion"] : nil;
    UIApplication.sharedApplication.idleTimerDisabled = YES; self.homeScroll.hidden = YES;
    self.pauseButton = [[UIBarButtonItem alloc] initWithTitle:@"暂停" style:UIBarButtonItemStylePlain
        target:self action:@selector(togglePause)];
    self.shutdownButton = [[UIBarButtonItem alloc] initWithTitle:@"关机" style:UIBarButtonItemStylePlain
        target:self action:@selector(shutdown)];
    [self runtimeChrome];
    self.guest = [GuestView new];
    __weak typeof(self) weakInputController = self;
    self.guest.nativeInputAllowed = ^BOOL {
        FirmwareController *controller = weakInputController;
        return controller.started && !controller.engineEnded && !controller.poweredOff &&
            !controller.paused && !controller.shuttingDown;
    };
    self.skin = [[FirmwareDeviceSkin alloc] initWithScreen:self.guest machine:machine];
    self.skin.translatesAutoresizingMaskIntoConstraints = NO;
    [self.view addSubview:self.skin];
    [NSLayoutConstraint activateConstraints:@[
        [self.skin.leadingAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.leadingAnchor],
        [self.skin.trailingAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.trailingAnchor],
        [self.skin.topAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.topAnchor],
        [self.skin.bottomAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor]]];
    self.displayLink = [CADisplayLink displayLinkWithTarget:self selector:@selector(frame)];
    [self.displayLink addToRunLoop:NSRunLoop.mainRunLoop forMode:NSRunLoopCommonModes];

    if (modern) {
        ONFModernBackend *backend = [[ONFModernBackend alloc]
            initWithDebuggerAttached:debuggerAttached];
        NSDictionary *display = [manifest[@"display"] isKindOfClass:NSDictionary.class]
            ? manifest[@"display"] : @{};
        if ([display[@"maximumContacts"] respondsToSelector:@selector(unsignedIntegerValue)])
            backend.maximumContacts = [display[@"maximumContacts"] integerValue];
        __weak typeof(self) weakSelf = self;
        __weak ONFModernBackend *weakBackend = backend;
        backend.stateChanged = ^(ONFGuestRuntimeState state) {
            FirmwareController *controller = weakSelf;
            ONFModernBackend *active = weakBackend;
            if (!active || controller.guestBackend != active || controller.engineEnded) return;
            fprintf(stderr, "[AARCH64-HOST-STATE] state=%ld\n", (long)state);
            controller.modernJITReady = active.isExecutionPrepared;
            controller.modernJITRequestPending = !controller.modernJITReady;
            if (state == ONFGuestRuntimeStateRunning) {
                controller.status.text = @"AArch64 虚拟机已开始执行，正在启动原始系统…";
            }
        };
        backend.stopped = ^(NSError *stopError) {
            ONFModernBackend *active = weakBackend;
            if (!active || weakSelf.guestBackend != active || weakSelf.engineEnded) return;
            weakSelf.modernJITReady = NO;
            weakSelf.modernJITRequestPending = NO;
            [NSNotificationCenter.defaultCenter postNotificationName:@"FirmwareEngineStopped"
                object:stopError ?: @0];
        };
        self.guestBackend = backend;
        self.guest.guestBackend = backend;
        self.skin.runtimeReady = ^BOOL { return weakBackend.isRunning; };
        self.skin.buttonHandler = ^(NSUInteger button, BOOL down) {
            if (!down) return;
            if (button == QEMU_IOS_BUTTON_HOME) { [weakBackend home]; return; }
            if (button == QEMU_IOS_BUTTON_POWER) { [weakSelf shutdown]; return; }
            fprintf(stderr, "[AARCH64-INPUT] host volume key %lu is not mapped by the current guest VirtioInput driver\n",
                    (unsigned long)button);
        };
        if (![backend startWithArguments:arguments error:&error]) {
            self.started = NO; self.guestBackend = nil; self.guest.guestBackend = nil;
            self.modernJITRequestPending = NO;
            [self.displayLink invalidate]; self.displayLink = nil;
            [self.skin removeFromSuperview]; self.skin = nil; self.guest = nil;
            self.homeScroll.hidden = NO; UIApplication.sharedApplication.idleTimerDisabled = NO;
            [NSFileManager.defaultManager removeItemAtURL:LaunchMarker() error:nil];
            [self refresh]; [self error:error ?: Failure(@"无法启动 AArch64 QEMU")]; return;
        }
        NSUInteger jitWaitGeneration = ++self.modernJITWaitGeneration;
        __weak typeof(self) weakStartedController = self;
        __weak ONFModernBackend *weakStartedBackend = backend;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 60 * NSEC_PER_SEC),
            dispatch_get_main_queue(), ^{
                FirmwareController *strongSelf = weakStartedController;
                ONFModernBackend *startedBackend = weakStartedBackend;
                if (!strongSelf || !startedBackend ||
                    strongSelf.modernJITWaitGeneration != jitWaitGeneration ||
                    strongSelf.guestBackend != startedBackend ||
                    strongSelf.engineEnded || startedBackend.isExecutionPrepared) return;
                if (![startedBackend cancelPendingStart]) return;
                strongSelf.modernJITRequestPending = NO;
                strongSelf.status.text = @"QEMU 原生 TCG prepare/detach 超时；客体没有开始执行。";
                [strongSelf error:Failure(
                    @"QEMU 的原生 TCG JIT 区域未在 60 秒内完成 universal.js prepare/detach。客体尚未进入执行；请检查 StikDebug 配对后重试。")];
            });
        [self runtimeChrome];
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    } else if (linuxUserspace) {
        ONFKernariumLinuxRuntimeConfiguration configuration = {};
        const BOOL imageBoot = [manifest[@"_onfLinuxImageBoot"] isEqual:@YES];
        configuration.bootShape = imageBoot
            ? ONFKernariumLinuxBootShapeImageDisk
            : ONFKernariumLinuxBootShapeLegacyOverlay;
        if (imageBoot) {
            configuration.imageURL = manifest[@"_onfLinuxRootfsURL"];
            configuration.imageInitPath = manifest[@"_onfLinuxImageInit"];
            configuration.dataDiskURL = manifest[@"_onfLinuxDataDiskURL"];
            configuration.dataDiskGiB = [manifest[@"_onfLinuxDataDiskGiB"] unsignedIntValue];
            configuration.dataLayout = [manifest[@"_onfLinuxDataLayout"] unsignedIntValue];
            if (idroidmonyLinux) {
                configuration.kernelURL = manifest[@"_onfLinuxKernelURL"];
                configuration.initrdURL = manifest[@"_onfLinuxInitrdURL"];
            }
            configuration.appleInputs = usingPreparedLinuxDataDisk
                ? @[] : self.verifiedLinuxAppleInputs;
            configuration.provisioningObserver = self;
        } else {
            configuration.rootfsURL = manifest[@"_onfLinuxRootfsURL"];
            configuration.overlayURL = manifest[@"_onfLinuxOverlayURL"];
        }
        configuration.guestMemoryMiB = [manifest[@"_onfLinuxMemoryMiB"] unsignedIntValue];
        self.linuxGuestMemoryMiB = configuration.guestMemoryMiB;
        configuration.guestProcessorCount = [manifest[@"_onfLinuxProcessorCount"] unsignedIntValue];
        self.linuxGuestProcessorCount = configuration.guestProcessorCount;
        configuration.displayWidth = [manifest[@"_onfLinuxDisplayWidth"] unsignedIntValue];
        configuration.displayHeight = [manifest[@"_onfLinuxDisplayHeight"] unsignedIntValue];
        configuration.dotsPerInch = [manifest[@"_onfLinuxDPI"] unsignedIntValue];
        configuration.enableIDroidmonyHostVulkan = idroidmonyLinux &&
            [[NSUserDefaults standardUserDefaults] boolForKey:@"ONFIDroidmonyHostVulkanEnabled"];
        configuration.idroidmonyGuestGPUPayloadVerified = idroidmonyLinux &&
            [manifest[@"_onfLinuxGuestGPUPayloadVerified"] boolValue];
        self.guestGPUPayloadVerified = idroidmonyLinux &&
            configuration.idroidmonyGuestGPUPayloadVerified != 0;
        id<ONFGuestRuntimeBackend> backend = nil;
        if (idroidmonyLinux) {
            backend = ONFMakeIDroidmonyRuntime(configuration, &error);
        } else {
            backend = ONFMakeKernariumLinuxRuntime(configuration, &error);
        }
        if (!backend) {
            self.started = NO; self.homeScroll.hidden = NO;
            UIApplication.sharedApplication.idleTimerDisabled = NO;
            [self.displayLink invalidate]; self.displayLink = nil;
            [self.skin removeFromSuperview]; self.skin = nil; self.guest = nil;
            [NSFileManager.defaultManager removeItemAtURL:LaunchMarker() error:nil];
            [self refresh]; [self error:error ?: Failure(idroidmonyLinux
                ? @"无法创建 iDroidmony JIT Linux 客体"
                : @"无法创建 Kernarium Linux 客体")];
            return;
        }
        self.verifiedLinuxManifest = nil;
        self.verifiedLinuxManifestFolder = nil;
        self.verifiedLinuxAppleInputs = nil;
        __weak typeof(self) weakSelf = self;
        __weak id<ONFGuestRuntimeBackend> weakBackend = backend;
        backend.stateChanged = ^(ONFGuestRuntimeState state) {
            FirmwareController *controller = weakSelf;
            id<ONFGuestRuntimeBackend> active = weakBackend;
            if (!active || controller.guestBackend != active || controller.engineEnded) return;
            fprintf(stderr, idroidmonyLinux
                ? "[IDROIDMONTY-LINUX-HOST-STATE] state=%ld\n"
                : "[KERNARIUM-LINUX-HOST-STATE] state=%ld\n", (long)state);
            controller.modernJITReady = [active isExecutionPrepared];
            if (controller.modernJITReady) controller.modernJITRequestPending = NO;
            if (state == ONFGuestRuntimeStateRunning) {
                if (controller.modernJITReady) {
                    controller.status.text = idroidmonyLinux
                        ? @"Linux 客体正在使用 iDroidmony JIT；ikernel / iOS launchd 尚未确认"
                        : @"Linux 客体正在使用 Kernarium JIT；ikernel / iOS launchd 尚未确认";
                } else {
                    controller.status.text = @"Linux 客体正在执行；JIT 状态尚未确认";
                }
            }
        };
        backend.stopped = ^(NSError *stopError) {
            id<ONFGuestRuntimeBackend> active = weakBackend;
            if (!active || weakSelf.guestBackend != active || weakSelf.engineEnded) return;
            [NSNotificationCenter.defaultCenter postNotificationName:@"FirmwareEngineStopped"
                object:stopError ?: @0];
        };
        self.guestBackend = backend;
        self.guest.guestBackend = backend;
        self.skin.runtimeReady = ^BOOL { return weakBackend.isRunning; };
        self.skin.buttonHandler = ^(NSUInteger button, BOOL down) {
            if (!down) return;
            if (button == QEMU_IOS_BUTTON_HOME) { [weakBackend home]; return; }
            if (button == QEMU_IOS_BUTTON_POWER) { [weakSelf shutdown]; return; }
        };
        if (idroidmonyLinux) {
            self.status.text = usingPreparedLinuxDataDisk
                ? @"数据盘已准备，跳过 Apple 输入复核；正在启动 iDroidmony JIT Linux 与 ikernel 面板…"
                : @"正在启动 iDroidmony JIT Linux 客体内核；Apple 准备/面板启动状态尚未确认";
        } else {
            self.status.text = imageBoot
                ? (usingPreparedLinuxDataDisk
                    ? @"数据盘已准备，跳过 Apple 输入复核；正在启动紧凑 EROFS 客体与 ikernel 面板…"
                    : @"正在启动紧凑 EROFS 客体内核；Apple 准备/面板启动状态尚未确认")
                : @"正在启动 Linux 用户态；iOS 用户态尚未确认";
        }
        if (idroidmonyLinux) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 60 * NSEC_PER_SEC),
                dispatch_get_main_queue(), ^{
                    FirmwareController *controller = weakSelf;
                    id<ONFGuestRuntimeBackend> active = weakBackend;
                    if (!controller || !active || controller.engineEnded ||
                        controller.guestBackend != active || [active isExecutionPrepared]) return;
                    controller.status.text = @"仍在等待 iDroidmony JIT 准备；没有强制中止引擎。待回到前台后，可打开运行日志查看进度。";
                    fprintf(stderr, "[IDROIDMONTY-JIT-WAIT] elapsed-ms=60000 prepared=0 outcome=unknown engine-not-cancelled=1\n");
                    fflush(stderr);
                });
        }
#endif
    } else if (prepared) {
        onios_set_host_foreground(true);
        if (!PreparationLaunch(folder, manifest)) {
            [self.displayLink invalidate]; self.displayLink = nil; [self.skin removeFromSuperview]; self.skin = nil; self.guest = nil;
            self.started = NO; self.homeScroll.hidden = NO; UIApplication.sharedApplication.idleTimerDisabled = NO;
            [NSFileManager.defaultManager removeItemAtURL:LaunchMarker() error:nil];
            [self error:Failure(@"生成设备未处于已确认停机状态，详情见运行日志")]; return;
        }
    } else {
        if (atomic_exchange(&FirmwareEngineClaimed, true)) {
            [self.displayLink invalidate]; self.displayLink = nil; [self.skin removeFromSuperview]; self.skin = nil; self.guest = nil;
            self.started = NO; self.homeScroll.hidden = NO; UIApplication.sharedApplication.idleTimerDisabled = NO;
            [NSFileManager.defaultManager removeItemAtURL:LaunchMarker() error:nil];
            [self error:Failure(@"解释器已被另一台设备占用")]; return;
        }
        pthread_attr_t attr; pthread_attr_init(&attr);
        pthread_attr_setstacksize(&attr, 8 * 1024 * 1024);
        pthread_attr_setdetachstate(&attr, PTHREAD_CREATE_DETACHED);
        pthread_t thread; void *context = (__bridge_retained void *)arguments;
        int result = pthread_create(&thread, &attr, RunVM, context);
        pthread_attr_destroy(&attr);
        if (result) {
            CFBridgingRelease(context); atomic_store(&FirmwareEngineClaimed, false);
            [self.displayLink invalidate]; self.displayLink = nil; [self.skin removeFromSuperview]; self.skin = nil; self.guest = nil;
            self.started = NO; self.homeScroll.hidden = NO; UIApplication.sharedApplication.idleTimerDisabled = NO;
            [NSFileManager.defaultManager removeItemAtURL:LaunchMarker() error:nil];
            [self error:Failure(@"无法创建解释执行线程")]; return;
        }
    }
    dispatch_async(dispatch_get_main_queue(), ^{ [self.view layoutIfNeeded];
        [self.guest refreshNativeDisplay];
        [self.guest layoutIfNeeded];
        [self.guest activateNativeDisplay];
        fprintf(stderr, "[HOST-RUNTIME-UI] controller=%s screen-in-skin=%d title-length=%lu right-buttons=%lu skin-width=%.1f backend=%s\n",
            class_getName(self.class), self.guest.superview == self.skin, (unsigned long)self.navigationItem.title.length,
            (unsigned long)self.navigationItem.rightBarButtonItems.count, self.skin.enclosure.size.width,
                (modern || linuxUserspace) ? self.guestBackendName.UTF8String : "arm32-legacy");
    });
}
- (void)frame {
    if (!self.started || self.engineEnded) return;
    if (self.restarting) {
        int state = onios_power_on_status();
        if (state == 1) return;
        self.restarting = NO;
        if (state < 0) { [self poweredDown]; [self error:Failure(@"设备冷复位未完成，已保持关机状态；原固件与存档保留。")]; return; }
    }
    BOOL modern = self.guestBackend != nil;
    if (!modern && !self.poweredOff && qemu_ios_ui_ready() && qemu_ios_ui_guest_shutdown_confirmed()) {
        [self poweredDown]; return;
    }
    // A native backend can need a measured surface before starting. Its
    // view presents directly; do not copy pixels or advance frame evidence.
    if (modern && !self.poweredOff && [self.guest refreshNativeDisplay]) return;
    if (![self guestReady] || self.paused) return;

    uint32_t modernWidth = 0, modernHeight = 0, modernStride = 0, modernSerial = 0;
    if (modern) {
        if (![self.guestBackend displayInfoWidth:&modernWidth height:&modernHeight
                                           stride:&modernStride serial:&modernSerial] ||
            (uint64_t)modernWidth * modernHeight * 4 > SIZE_MAX || modernSerial == (uint32_t)self.serial) return;
    } else if (!onios_frame_changed(self.serial)) {
        return;
    }

    static FirmwareFramePool pool;
    static CGColorSpaceRef colors;
    static dispatch_once_t colorOnce;
    dispatch_once(&colorOnce, ^{ colors = CGColorSpaceCreateDeviceRGB(); });
    int width = modern ? (int)modernWidth : 0;
    int height = modern ? (int)modernHeight : 0;
    if (!modern) qemu_ios_ui_frame_size(&width, &height);
    if (width <= 0 || height <= 0 || (size_t)width > SIZE_MAX / 4 / (size_t)height) return;
    size_t size = (size_t)width * (size_t)height * 4;
    FirmwareFrameSlot *slot = FirmwareFrameAcquire(&pool, size);
    if (!slot) { self.frameBusy++; return; }
    uint64_t serial = self.serial;
    double began = CACurrentMediaTime();
    BOOL copiedOK = NO;
    if (modern) {
        uint32_t frameWidth = 0, frameHeight = 0, frameStride = 0, frameSerial = 0;
        int bytes = [self.guestBackend copyFrameInto:slot->bytes capacity:slot->capacity
            width:&frameWidth height:&frameHeight stride:&frameStride serial:&frameSerial];
        copiedOK = bytes > 0 && frameWidth == modernWidth && frameHeight == modernHeight &&
                   frameStride == frameWidth * 4 && modernStride == frameStride &&
                   (size_t)bytes == (size_t)frameStride * (size_t)frameHeight;
        if (copiedOK) { width = (int)frameWidth; height = (int)frameHeight; serial = frameSerial; }
    } else {
        copiedOK = onios_copy_frame(slot->bytes, slot->capacity, &width, &height, &serial);
    }
    if (!copiedOK) { FirmwareFrameRelease(slot); return; }
    double copied = CACurrentMediaTime();
    size = (size_t)width * (size_t)height * 4;
    CGDataProviderRef provider = CGDataProviderCreateWithData(slot, slot->bytes, size, FirmwareFrameProviderRelease);
    if (!provider) { FirmwareFrameRelease(slot); return; }
    CGImageRef image = CGImageCreate(width, height, 8, 32, width * 4, colors,
        kCGBitmapByteOrder32Little | kCGImageAlphaNoneSkipFirst, provider, NULL, NO, kCGRenderingIntentDefault);
    if (!image) { CGDataProviderRelease(provider); return; }
    [CATransaction begin]; [CATransaction setDisableActions:YES];
    self.guest.layer.contents = (__bridge id)image;
    self.guest.nativeSize = CGSizeMake(width, height);
    [CATransaction commit];
    self.serial = serial;
    atomic_store_explicit(&PresentedSerial, serial, memory_order_relaxed);
    CGImageRelease(image); CGDataProviderRelease(provider);
    self.frameCount++; self.frameCopyTime += copied - began;
    double now = CACurrentMediaTime(); self.frameImageTime += now - copied;
    if (!self.frameReportAt) self.frameReportAt = began;
    if (now - self.frameReportAt >= 5) {
        fprintf(stderr, "[HOST-PRESENT] backend=%s submissions=%llu interval-ms=%.1f copy-avg-ms=%.3f image-avg-ms=%.3f pool-busy=%llu\n",
            modern ? self.guestBackendName.UTF8String : "arm32-legacy", (unsigned long long)self.frameCount,
            (now - self.frameReportAt) * 1000, self.frameCopyTime * 1000 / self.frameCount,
            self.frameImageTime * 1000 / self.frameCount, (unsigned long long)self.frameBusy);
        self.frameCount = self.frameBusy = 0; self.frameCopyTime = self.frameImageTime = 0; self.frameReportAt = now;
    }
}
- (void)poweredDown {
    self.shuttingDown=NO;self.poweredOff=YES;self.paused=YES;
    self.frameCount=self.frameBusy=0;self.frameReportAt=self.frameCopyTime=self.frameImageTime=0;
    [self.guest releaseTouches];[self.skin releaseButtons];
    [self.displayLink invalidate];self.displayLink=nil;
    self.skin.hidden=YES;self.homeScroll.hidden=NO;
    self.navigationItem.titleView=nil;self.title=@"OldNew 固件";
    self.navigationItem.largeTitleDisplayMode=UINavigationItemLargeTitleDisplayModeAutomatic;
    self.logButton.image=nil;self.logButton.title=@"运行日志";
    self.navigationItem.rightBarButtonItems=@[self.logButton];self.navigationItem.leftBarButtonItems=nil;
    UIApplication.sharedApplication.idleTimerDisabled=NO;
    [NSFileManager.defaultManager removeItemAtURL:LaunchMarker() error:nil];
    [self refresh];
    fprintf(stderr,"[HOST-SHUTDOWN] guest-confirmed=1 retained-machine=1 can-power-on-again=1\n");
}
- (void)togglePause {
    if (![self guestReady] || self.shuttingDown) return;
    [self.guest releaseTouches]; [self.skin releaseButtons];
    BOOL nextPaused = !self.paused;
    if (self.guestBackend) {
        if (!(nextPaused ? [self.guestBackend pause] : [self.guestBackend resume])) return;
    } else if (nextPaused) qemu_ios_ui_pause(); else qemu_ios_ui_resume();
    self.paused = nextPaused;
    self.pausedForBackground = NO;
    self.pauseButton.title = self.paused ? @"继续" : @"暂停";
    self.pauseButton.image = [UIImage systemImageNamed:self.paused ? @"play.fill" : @"pause.fill"];
    self.pauseButton.accessibilityLabel = self.pauseButton.title;
}
- (void)importIPA {
    if (![self guestReady] || self.guestBackend || self.shuttingDown || self.installer.busy) return;
    self.ipaPicker = YES;
    UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc] initForOpeningContentTypes:
        @[[UTType typeWithFilenameExtension:@"ipa"] ?: UTTypeZIP] asCopy:NO];
    picker.delegate = self; [self presentViewController:picker animated:YES completion:nil];
}
- (void)documentPickerWasCancelled:(UIDocumentPickerViewController *)controller {
    self.ipaPicker = NO;
    self.linuxPicker = NO;
}
- (void)installIPA:(NSURL *)url {
    if (![self guestReady] || self.guestBackend || self.shuttingDown || self.installer.busy) return;
    if (self.paused) { self.paused = NO; qemu_ios_ui_resume(); [self runtimeChrome]; }
    self.installer = [GuestIPAInstaller new]; self.shutdownButton.enabled = NO; self.pauseButton.enabled = NO;
    UIAlertController *progress = [UIAlertController alertControllerWithTitle:@"安装 IPA" message:@"正在准备…"
        preferredStyle:UIAlertControllerStyleAlert];
    [progress addAction:[UIAlertAction actionWithTitle:@"取消" style:UIAlertActionStyleCancel handler:^(UIAlertAction *action){ self.installer.canceled = YES; }]];
    __weak typeof(self) weak = self; __weak UIAlertController *weakProgress = progress;
    self.installer.progress = ^(NSString *message,double fraction){ weakProgress.message = message; };
    self.installer.completion = ^(NSError *error){
        weak.shutdownButton.enabled = weak.pauseButton.enabled = !weak.shuttingDown;
        void (^show)(void) = ^{
            if (!weak.view.window) return;
            UIAlertController *result = [UIAlertController alertControllerWithTitle:error ? @"安装未完成" : @"安装完成"
                message:error.localizedDescription ?: @"可以在客体系统桌面打开应用。" preferredStyle:UIAlertControllerStyleAlert];
            [result addAction:[UIAlertAction actionWithTitle:@"好" style:UIAlertActionStyleDefault handler:nil]];
            [weak presentViewController:result animated:YES completion:nil];
        };
        if (weak.presentedViewController == weakProgress) [weak dismissViewControllerAnimated:YES completion:show]; else show();
    };
    [self presentViewController:progress animated:YES completion:^{ [self.installer installURL:url guestVersion:self.guestVersion]; }];
}
- (void)shutdown {
    if (![self guestReady] || self.shuttingDown || self.installer.busy) return;
    [self.guest releaseTouches]; [self.skin releaseButtons];
    if (self.paused) {
        BOOL resumed = self.guestBackend ? [self.guestBackend resume] : (qemu_ios_ui_resume(), YES);
        if (!resumed) { [self error:Failure(@"系统无法恢复运行，暂时不能关机。")]; return; }
        self.paused = NO; self.pauseButton.title = @"暂停";
    }
    BOOL accepted = self.guestBackend ? [self.guestBackend shutdown] : qemu_ios_ui_shutdown() != 0;
    fprintf(stderr, "[HOST-SHUTDOWN backend=%s] accepted=%d\n",
            self.guestBackend ? self.guestBackendName.UTF8String : "arm32-legacy", accepted);
    if (!accepted) { [self error:Failure(@"系统暂时无法关机，请稍后再试。")]; return; }
    self.shuttingDown = YES; self.shutdownButton.title = @"关机中";
    self.shutdownButton.enabled = self.pauseButton.enabled = NO;
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    [self finishLinuxCacheRepairInputs:nil error:Failure(@"系统正在关机，缓存恢复已取消")];
#endif
}
- (void)home {
    if (![self guestReady]) return;
    if (self.guestBackend) { [self.guestBackend home]; return; }
    qemu_ios_ui_button(QEMU_IOS_BUTTON_HOME, true);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        qemu_ios_ui_button(QEMU_IOS_BUTTON_HOME, false);
    });
}
- (void)background {
    [self.guest releaseTouches]; [self.skin releaseButtons];
    if (self.guestBackend) {
        self.backgroundAt = CACurrentMediaTime();
        if (!self.poweredOff && !self.paused && [self.guestBackend pause]) {
            self.pausedForBackground = YES;
            self.paused = YES; self.pauseButton.title = @"继续";
            self.pauseButton.image = [UIImage systemImageNamed:@"play.fill"];
            self.pauseButton.accessibilityLabel = @"继续";
        }
        fprintf(stderr, "[HOST-RUNTIME-BACKGROUND] run-id=%s paused=%d background-hold=%d\n",
            self.runtimeRunID.UTF8String ?: "none", self.paused, self.pausedForBackground);
        return;
    }
    onios_set_host_foreground(false);
    qemu_ios_set_foreground(false);
    if (!self.poweredOff && qemu_ios_ui_ready()) qemu_ios_ui_pause();
}
- (void)foreground {
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    if (self.linuxCacheRepairInputsCompletion)
        [self scheduleLinuxCacheRepairRetryAfter:0.0];
#endif
    if (self.guestBackend) {
        const CFTimeInterval now = CACurrentMediaTime();
        if (self.pausedForBackground && self.paused && !self.poweredOff && [self.guestBackend resume]) {
            self.pausedForBackground = NO;
            self.paused = NO; self.pauseButton.title = @"暂停";
            self.pauseButton.image = [UIImage systemImageNamed:@"pause.fill"];
            self.pauseButton.accessibilityLabel = @"暂停";
        }
        if (self.backgroundAt > 0) {
            fprintf(stderr, "[HOST-RUNTIME-FOREGROUND] run-id=%s gap-ms=%.0f paused=%d background-hold=%d\n",
                self.runtimeRunID.UTF8String ?: "none", (now - self.backgroundAt) * 1000,
                self.paused, self.pausedForBackground);
            self.backgroundAt = 0;
        }
        return;
    }
    onios_set_host_foreground(true);
    if (!IPSWGenerationManager.shared.busy && !self.poweredOff && !self.restarting) {
        qemu_ios_set_foreground(true);
        if (self.paused && qemu_ios_ui_ready()) qemu_ios_ui_pause();
    }
}
@end

@interface FirmwareApp : UIResponder <UIApplicationDelegate>
@end
@implementation FirmwareApp
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options {
#if defined(ONF_ENABLE_KERNARIUM_LINUX)
    ScheduleBundledKernariumLinuxRegistration();
#endif
    [IPSWTaskManager shared];
    return YES;
}
- (void)application:(UIApplication *)application handleEventsForBackgroundURLSession:(NSString *)identifier
        completionHandler:(void (^)(void))completionHandler {
    if (![identifier isEqual:IPSWSessionID]) { completionHandler(); return; }
    IPSWTaskManager *manager = IPSWTaskManager.shared;
    manager.sessionCompletion = completionHandler;
    if (manager.sessionEventsFinished) {
        manager.sessionEventsFinished = NO; manager.sessionCompletion = nil; completionHandler();
    }
}
@end

@interface FirmwareScene : UIResponder <UIWindowSceneDelegate>
@property(nonatomic) UIWindow *window;
@end
@implementation FirmwareScene
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    if (![scene isKindOfClass:UIWindowScene.class]) return;
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController = [[UINavigationController alloc] initWithRootViewController:[FirmwareController new]];
    [self.window makeKeyAndVisible];
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        DiagnosticsStart();
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(FirmwareApp.class));
    }
}
