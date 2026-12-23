// Host controls only. The displayed system UI comes from the guest framebuffer.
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
#import <CommonCrypto/CommonDigest.h>
#import <zlib.h>
#import <stdatomic.h>
#import <objc/runtime.h>
#import "FramePool.h"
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
#import "ModernGuestPackage.inc"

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

#import "ArchiveImport.inc"
#import "Diagnostics.inc"
#import "RuntimeLog.inc"
#import "IPSWDownloads.inc"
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
            [NSFileManager.defaultManager removeItemAtURL:LaunchMarker() error:nil];
            [NSNotificationCenter.defaultCenter postNotificationName:@"FirmwareEngineStopped" object:@(status)];
        });
    }
    return NULL;
}

@interface GuestView : UIView
@property(nonatomic) NSMutableDictionary<NSValue *, NSNumber *> *contacts;
@property(nonatomic) CGRect guestRect;
@property(nonatomic) CGSize nativeSize;
@property(nonatomic) ONFModernBackend *modernBackend;
- (void)releaseTouches;
@end

@implementation GuestView
- (void)layoutSubviews {
    [super layoutSubviews];
    CGSize pixels = self.nativeSize; if (pixels.width <= 0 || pixels.height <= 0) return;
    CGFloat scale = fmin(self.bounds.size.width / pixels.width, self.bounds.size.height / pixels.height);
    self.guestRect = CGRectMake((self.bounds.size.width-pixels.width*scale)/2, (self.bounds.size.height-pixels.height*scale)/2,
        pixels.width*scale, pixels.height*scale);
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
- (void)deliver:(UITouch *)touch phase:(int)phase {
    NSValue *key = [NSValue valueWithNonretainedObject:touch];
    NSNumber *slot = self.contacts[key];
    CGPoint point = [touch locationInView:self];
    if (!slot && phase == QEMU_IOS_TOUCH_BEGIN && CGRectContainsPoint(self.guestRect, point)) {
        NSUInteger maximum = self.modernBackend ? self.modernBackend.maximumContacts : 2;
        for (NSUInteger i = 0; i < maximum; i++) {
            if (![self.contacts.allValues containsObject:@(i)]) {
                slot = @(i); self.contacts[key] = slot; break;
            }
        }
    }
    if (!slot || CGRectIsEmpty(self.guestRect)) return;
    double x = fmin(1, fmax(0, (point.x - self.guestRect.origin.x) / self.guestRect.size.width));
    double y = fmin(1, fmax(0, (point.y - self.guestRect.origin.y) / self.guestRect.size.height));
    if (self.modernBackend) {
        [self.modernBackend touchSlot:slot.unsignedIntValue action:(enum onios_aarch64_touch_action)phase
                         normalizedX:x normalizedY:y];
    } else if (slot.intValue == 0) qemu_ios_ui_touch(0, phase, x, y);
    else qemu_ios_ui_touch2(phase, x, y);
    if (phase == QEMU_IOS_TOUCH_END) [self.contacts removeObjectForKey:key];
}
- (void)touchesBegan:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    for (UITouch *touch in touches) [self deliver:touch phase:QEMU_IOS_TOUCH_BEGIN];
}
- (void)touchesMoved:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    for (UITouch *touch in touches) [self deliver:touch phase:QEMU_IOS_TOUCH_UPDATE];
}
- (void)touchesEnded:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    for (UITouch *touch in touches) [self deliver:touch phase:QEMU_IOS_TOUCH_END];
}
- (void)touchesCancelled:(NSSet<UITouch *> *)touches withEvent:(UIEvent *)event {
    for (UITouch *touch in touches) [self deliver:touch phase:QEMU_IOS_TOUCH_END];
}
- (void)releaseTouches {
    if (self.modernBackend) {
        for (NSNumber *slot in self.contacts.allValues) {
            [self.modernBackend touchSlot:slot.unsignedIntValue action:ONIOS_AARCH64_TOUCH_CANCEL
                             normalizedX:0 normalizedY:0];
        }
    } else {
        if ([self.contacts.allValues containsObject:@0]) qemu_ios_ui_touch(0, QEMU_IOS_TOUCH_END, 0, 0);
        if ([self.contacts.allValues containsObject:@1]) qemu_ios_ui_touch2(QEMU_IOS_TOUCH_END, 0, 0);
    }
    [self.contacts removeAllObjects];
}
@end

@interface FirmwareController : UIViewController <UIDocumentPickerDelegate>
@property(nonatomic) UIStackView *list;
@property(nonatomic) UIScrollView *homeScroll;
@property(nonatomic) UILabel *status;
@property(nonatomic) GuestView *guest;
@property(nonatomic) FirmwareDeviceSkin *skin;
@property(nonatomic, strong) ONFModernBackend *modernBackend;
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
@property(nonatomic, copy) NSString *modernBackendName;
@property(nonatomic) NSUInteger modernJITWaitGeneration;
@property(nonatomic) NSURL *activeFolder;
@property(nonatomic) BOOL ipaPicker;
@property(nonatomic) NSString *guestVersion;
@property(nonatomic) GuestIPAInstaller *installer;
@property(nonatomic, strong) UIBarButtonItem *logButton;
@property(nonatomic, strong) UIBarButtonItem *importButton;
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
    self.navigationItem.rightBarButtonItems = @[self.shutdownButton,self.pauseButton,self.logButton];
    UIBarButtonItem *home = [[UIBarButtonItem alloc] initWithImage:[UIImage systemImageNamed:@"house"]
        style:UIBarButtonItemStylePlain target:self action:@selector(home)]; home.accessibilityLabel = @"Home";
    if (self.modernBackend) {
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
    self.navigationItem.rightBarButtonItems = @[self.importButton, self.logButton];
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
    __weak typeof(self) weakSelf = self;
    controller.onImportPreparedDevice = ^{
        [weakSelf.navigationController popToRootViewControllerAnimated:YES];
        if (weakSelf && !weakSelf.started) [weakSelf refresh];
    };
    [self.navigationController pushViewController:controller animated:YES];
}
- (void)sourcesChanged:(NSNotification *)notification { [self refresh]; }
- (void)engineStopped:(NSNotification *)notification {
    self.engineEnded = YES; self.installer.canceled = YES;
    [self.displayLink invalidate]; self.displayLink = nil;
    [self.skin releaseButtons]; [self.guest releaseTouches];
    self.skin.hidden = YES; self.homeScroll.hidden = NO; self.navigationItem.titleView = nil; self.title = @"OldNew 固件";
    self.navigationItem.largeTitleDisplayMode = UINavigationItemLargeTitleDisplayModeAutomatic;
    self.status.text = [NSString stringWithFormat:@"引擎已停止（状态 %@）。日志保存在 Documents/Firmware-host.log。请完全重开宿主后再启动固件。", notification.object];
    self.navigationItem.rightBarButtonItems = @[self.logButton];
    self.navigationItem.leftBarButtonItem = nil;
    UIApplication.sharedApplication.idleTimerDisabled = NO;
    fprintf(stderr, "[HOST-VM-STOPPED] status=%s\n", [notification.object description].UTF8String);
}
- (void)memoryWarning:(NSNotification *)notification {
    fprintf(stderr, "[HOST-MEMORY-WARNING] vm-ready=%d serial=%llu\n", [self guestReady], (unsigned long long)self.serial);
    fflush(stderr);
}
- (void)refresh {
    if (self.started && !self.poweredOff) return;
    for (UIView *view in self.list.arrangedSubviews.copy) if (view != self.status) [view removeFromSuperview];
    self.status.text = self.poweredOff ? @"系统已关机，点击原设备即可再次启动。" : @"让旧时光，在新设备上继续。";
    __weak typeof(self) weakSelf = self;
    [self.list addArrangedSubview:FirmwareCard(@"iPhoneOS · iOS", @"固件库 · 下载、导入与运行", @"iphone.gen1", UIColor.systemIndigoColor,
        ^{ [weakSelf showDownloads]; })];
    [self.list addArrangedSubview:FirmwareHeading(@"我的设备")];
    NSArray<NSURL *> *items = [[NSFileManager defaultManager] contentsOfDirectoryAtURL:Library()
        includingPropertiesForKeys:nil options:NSDirectoryEnumerationSkipsHiddenFiles error:nil];
    NSUInteger devices = 0;
    for (NSURL *folder in items) {
        NSError *error = nil;
        NSDictionary *manifest = Validate(folder, &error);
        if (!manifest) continue;
        devices++;
        NSString *subtitle = @"已准备 · 轻点启动";
        UIColor *accent = UIColor.systemBlueColor;
        if ([manifest[@"format"] isEqual:@3]) {
            subtitle = @"启动镜像未生成 · iOS GPU/显示桥未接通";
            accent = UIColor.systemOrangeColor;
        } else if ([manifest[@"format"] isEqual:@2]) {
            subtitle = @"客体镜像已导入 · 系统启动尚未验证";
            accent = UIColor.systemOrangeColor;
        }
        [self.list addArrangedSubview:FirmwareCard(manifest[@"name"] ?: folder.lastPathComponent,
            subtitle, @"play.rectangle.fill", accent, ^{ [weakSelf start:folder]; })];
    }
    if (!devices) [self.list addArrangedSubview:FirmwareCard(@"添加第一个设备", @"导入已准备的固件文件夹", @"plus", UIColor.systemBlueColor,
        ^{ [weakSelf importFolder]; })];
    [self.list addArrangedSubview:FirmwareHeading(@"资源与工具")];
    NSUInteger resources = IPSWRecords().count;
    [self.list addArrangedSubview:FirmwareCard(@"下载固件", [NSString stringWithFormat:@"苹果官方下载 · %lu 项资源", (unsigned long)resources],
        @"arrow.down.circle.fill", UIColor.systemTealColor, ^{ [weakSelf showDownloads]; })];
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
    if (self.started) return;
    // LiveContainer/FileImportFix hooks the modern asCopy initializer and may
    // force asCopy=YES. UIKit throws for folder imports in that mode, even if
    // the caller supplied NO. The legacy open-in-place initializer has no
    // asCopy argument and keeps folder selection compatible with that hook.
    UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc]
        initWithDocumentTypes:@[UTTypeFolder.identifier] inMode:UIDocumentPickerModeOpen];
    picker.delegate = self;
    [self presentViewController:picker animated:YES completion:nil];
}
- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    NSURL *source = urls.firstObject;
    if (self.ipaPicker) { self.ipaPicker = NO; if (source) [self installIPA:source]; return; }
    if (!source || self.started) return;
    self.status.text = @"正在复制固件，请保持应用打开…";
    self.importButton.enabled = NO;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY, 0), ^{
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
                } else if (Validate(readable, &error)) {
                    [[NSFileManager defaultManager] copyItemAtURL:readable toURL:staging error:&error];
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
            self.importButton.enabled = YES;
            [self refresh];
            if (error) [self error:error];
        });
    });
}
- (BOOL)guestReady {
    return self.modernBackend ? self.modernBackend.isRunning : qemu_ios_ui_ready();
}
- (void)start:(NSURL *)folder {
    if (IPSWGenerationManager.shared.busy) { [self error:Failure(@"正在准备设备，请等待生成结束")]; return; }
    if (self.started) {
        if (self.modernBackend && self.engineEnded) {
            self.started = NO; self.engineEnded = NO; self.modernBackend = nil;
            self.poweredOff = YES; self.paused = NO;
        } else if (self.poweredOff && !self.engineEnded && [folder isEqual:self.activeFolder] && !self.modernBackend) {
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
    NSError *error = nil;
    NSDictionary *manifest = Validate(folder, &error);
    if (!manifest) { [self error:error]; return; }
    BOOL modern = [manifest[@"format"] isEqual:@2] || [manifest[@"format"] isEqual:@3];
    self.modernBackendName = modern ? ONFModernBackendName(manifest) : nil;
    BOOL prepared = !modern && PreparationOwnsDevice(folder);
    if (!modern && !prepared && atomic_load(&FirmwareEngineClaimed)) {
        [self error:Failure(@"当前进程保留了另一台设备，请重开宿主切换；镜像已保留。")]; return;
    }

    NSMutableArray<NSString *> *arguments = nil;
    NSDictionary *profile = nil;
    NSString *machine = manifest[@"machine"];
    if (modern) {
        arguments = [ONFModernArguments(folder, manifest, &error) mutableCopy];
        if (!arguments) { [self error:error ?: Failure(@"无法生成 AArch64 QEMU 参数")]; return; }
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
    debuggerAttached = modern;
#else
    if (modern && !self.modernDebuggerAttachedForLaunch) {
        if (!self.stikDebugHandshake) self.stikDebugHandshake = [ONFStikDebugHandshake new];
        self.status.text = ONFStikDebugSupportsURL()
            ? @"正在请求 StikDebug 附加…"
            : @"iOS 16–17.3：等待 AltJIT/外部调试器附加…";
        [self.stikDebugHandshake requestJITWithCompletion:^(BOOL attached, NSError *jitError) {
            if (!attached) {
                self.status.text = jitError.localizedDescription ?: @"StikDebug 请求失败";
                [self error:jitError ?: Failure(@"StikDebug 未附加到宿主进程")];
                return;
            }
            self.modernDebuggerAttachedForLaunch = YES;
            self.status.text = @"StikDebug 已附加，正在准备 QEMU 原生 TCG 区域…";
            [self start:folder];
        }];
        return;
    }
    debuggerAttached = modern && self.modernDebuggerAttachedForLaunch &&
        ONFStikDebugDebuggerAttached();
#endif
    if (modern && !debuggerAttached) {
        self.modernDebuggerAttachedForLaunch = NO;
        [self error:Failure(@"StikDebug 调试器已脱离，QEMU 尚未启动")];
        return;
    }
    if (modern) self.modernDebuggerAttachedForLaunch = NO;

    [[arguments componentsJoinedByString:@"\n"] writeToURL:LaunchMarker() atomically:YES encoding:NSUTF8StringEncoding error:nil];
    fprintf(stderr, "[FIRMWARE-ARGS backend=%s]\n%s\n", modern ? self.modernBackendName.UTF8String : "arm32-legacy",
            [arguments componentsJoinedByString:@"\n"].UTF8String); fflush(stderr);

    self.started = YES; self.engineEnded = NO; self.shuttingDown = NO; self.poweredOff = NO; self.paused = NO;
    self.activeFolder = folder; self.serial = 0;
    self.guestVersion = [manifest[@"osVersion"] isKindOfClass:NSString.class] ? manifest[@"osVersion"] : nil;
    UIApplication.sharedApplication.idleTimerDisabled = YES; self.homeScroll.hidden = YES;
    self.pauseButton = [[UIBarButtonItem alloc] initWithTitle:@"暂停" style:UIBarButtonItemStylePlain
        target:self action:@selector(togglePause)];
    self.shutdownButton = [[UIBarButtonItem alloc] initWithTitle:@"关机" style:UIBarButtonItemStylePlain
        target:self action:@selector(shutdown)];
    [self runtimeChrome];
    self.guest = [GuestView new];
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
        backend.stateChanged = ^(enum onios_aarch64_host_state state) {
            fprintf(stderr, "[AARCH64-HOST-STATE] state=%d\n", state);
            if (state == ONIOS_AARCH64_HOST_RUNNING) {
                weakSelf.status.text = @"AArch64 虚拟机已开始执行，正在启动原始系统…";
            }
        };
        backend.stopped = ^(NSError *stopError) {
            [NSNotificationCenter.defaultCenter postNotificationName:@"FirmwareEngineStopped"
                object:stopError ?: @0];
        };
        self.modernBackend = backend;
        self.guest.modernBackend = backend;
        __weak ONFModernBackend *weakBackend = backend;
        self.skin.runtimeReady = ^BOOL { return weakBackend.isRunning; };
        self.skin.buttonHandler = ^(NSUInteger button, BOOL down) {
            if (!down) return;
            if (button == QEMU_IOS_BUTTON_HOME) { [weakBackend home]; return; }
            if (button == QEMU_IOS_BUTTON_POWER) { [weakSelf shutdown]; return; }
            fprintf(stderr, "[AARCH64-INPUT] host volume key %lu is not mapped by the current guest VirtioInput driver\n",
                    (unsigned long)button);
        };
        if (![backend startWithArguments:arguments error:&error]) {
            self.started = NO; self.modernBackend = nil; self.guest.modernBackend = nil;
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
                    strongSelf.modernBackend != startedBackend ||
                    strongSelf.engineEnded || startedBackend.isJITPrepared) return;
                if (![startedBackend cancelPendingJITStart]) return;
                strongSelf.status.text = @"QEMU 原生 TCG prepare/detach 超时；客体没有开始执行。";
                [strongSelf error:Failure(
                    @"QEMU 的原生 TCG JIT 区域未在 60 秒内完成 universal.js prepare/detach。客体尚未进入执行；请检查 StikDebug 配对后重试。")];
            });
        [self runtimeChrome];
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
        fprintf(stderr, "[HOST-RUNTIME-UI] controller=%s screen-in-skin=%d title-length=%lu right-buttons=%lu skin-width=%.1f backend=%s\n",
            class_getName(self.class), self.guest.superview == self.skin, (unsigned long)self.navigationItem.title.length,
            (unsigned long)self.navigationItem.rightBarButtonItems.count, self.skin.enclosure.size.width,
                modern ? self.modernBackendName.UTF8String : "arm32-legacy");
    });
}
- (void)frame {
    if (self.restarting) {
        int state = onios_power_on_status();
        if (state == 1) return;
        self.restarting = NO;
        if (state < 0) { [self poweredDown]; [self error:Failure(@"设备冷复位未完成，已保持关机状态；原固件与存档保留。")]; return; }
    }
    BOOL modern = self.modernBackend != nil;
    if (!modern && !self.poweredOff && qemu_ios_ui_ready() && qemu_ios_ui_guest_shutdown_confirmed()) {
        [self poweredDown]; return;
    }
    if (![self guestReady] || self.paused) return;

    uint32_t modernWidth = 0, modernHeight = 0, modernStride = 0, modernSerial = 0;
    if (modern) {
        if (![self.modernBackend displayInfoWidth:&modernWidth height:&modernHeight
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
        int bytes = [self.modernBackend copyFrameInto:slot->bytes capacity:slot->capacity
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
            modern ? self.modernBackendName.UTF8String : "arm32-legacy", (unsigned long long)self.frameCount,
            (now - self.frameReportAt) * 1000, self.frameCopyTime * 1000 / self.frameCount,
            self.frameImageTime * 1000 / self.frameCount, (unsigned long long)self.frameBusy);
        self.frameCount = self.frameBusy = 0; self.frameCopyTime = self.frameImageTime = 0; self.frameReportAt = now;
    }
    CGSize bounds = self.guest.bounds.size;
    CGFloat scale = fmin(bounds.width / width, bounds.height / height);
    self.guest.guestRect = CGRectMake((bounds.width - width * scale) / 2, (bounds.height - height * scale) / 2,
                                      width * scale, height * scale);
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
    if (self.modernBackend) {
        if (!(nextPaused ? [self.modernBackend pause] : [self.modernBackend resume])) return;
    } else if (nextPaused) qemu_ios_ui_pause(); else qemu_ios_ui_resume();
    self.paused = nextPaused;
    self.pauseButton.title = self.paused ? @"继续" : @"暂停";
    self.pauseButton.image = [UIImage systemImageNamed:self.paused ? @"play.fill" : @"pause.fill"];
    self.pauseButton.accessibilityLabel = self.pauseButton.title;
}
- (void)importIPA {
    if (![self guestReady] || self.modernBackend || self.shuttingDown || self.installer.busy) return;
    self.ipaPicker = YES;
    UIDocumentPickerViewController *picker = [[UIDocumentPickerViewController alloc] initForOpeningContentTypes:
        @[[UTType typeWithFilenameExtension:@"ipa"] ?: UTTypeZIP] asCopy:NO];
    picker.delegate = self; [self presentViewController:picker animated:YES completion:nil];
}
- (void)documentPickerWasCancelled:(UIDocumentPickerViewController *)controller { self.ipaPicker = NO; }
- (void)installIPA:(NSURL *)url {
    if (![self guestReady] || self.modernBackend || self.shuttingDown || self.installer.busy) return;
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
        BOOL resumed = self.modernBackend ? [self.modernBackend resume] : (qemu_ios_ui_resume(), YES);
        if (!resumed) { [self error:Failure(@"系统无法恢复运行，暂时不能关机。")]; return; }
        self.paused = NO; self.pauseButton.title = @"暂停";
    }
    BOOL accepted = self.modernBackend ? [self.modernBackend shutdown] : qemu_ios_ui_shutdown() != 0;
    fprintf(stderr, "[HOST-SHUTDOWN backend=%s] accepted=%d\n",
            self.modernBackend ? self.modernBackendName.UTF8String : "arm32-legacy", accepted);
    if (!accepted) { [self error:Failure(@"系统暂时无法关机，请稍后再试。")]; return; }
    self.shuttingDown = YES; self.shutdownButton.title = @"关机中";
    self.shutdownButton.enabled = self.pauseButton.enabled = NO;
}
- (void)home {
    if (![self guestReady]) return;
    if (self.modernBackend) { [self.modernBackend home]; return; }
    qemu_ios_ui_button(QEMU_IOS_BUTTON_HOME, true);
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
        qemu_ios_ui_button(QEMU_IOS_BUTTON_HOME, false);
    });
}
- (void)background {
    [self.guest releaseTouches]; [self.skin releaseButtons];
    if (self.modernBackend) {
        if (!self.poweredOff && !self.paused && [self.modernBackend pause]) {
            self.paused = YES; self.pauseButton.title = @"继续";
            self.pauseButton.image = [UIImage systemImageNamed:@"play.fill"];
            self.pauseButton.accessibilityLabel = @"继续";
        }
        return;
    }
    onios_set_host_foreground(false);
    qemu_ios_set_foreground(false);
    if (!self.poweredOff && qemu_ios_ui_ready()) qemu_ios_ui_pause();
}
- (void)foreground {
    if (self.modernBackend) {
        if (self.paused && !self.poweredOff && [self.modernBackend resume]) {
            self.paused = NO; self.pauseButton.title = @"暂停";
            self.pauseButton.image = [UIImage systemImageNamed:@"pause.fill"];
            self.pauseButton.accessibilityLabel = @"暂停";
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
