// GPL-2.0-or-later. Runtime-isolated AArch64 full-system backend.
//
// The legacy iPhoneOS3-7 engine is linked directly into this application.
// The AArch64 engine is loaded with RTLD_LOCAL and called only through an
// explicit function table.  Both libraries export some historical names, so
// the modern path never resolves one by linking both dylibs globally.
#ifndef ONFW_MODERN_FIRMWARE_BACKEND_INC
#define ONFW_MODERN_FIRMWARE_BACKEND_INC

#import <dlfcn.h>
#import <TargetConditionals.h>
#import <math.h>
#import <stdatomic.h>
#import "../engine/aarch64_host_bridge.h"
#define qemu_ios_ui_attach onfw_aarch64_qemu_ui_attach_decl
#define qemu_ios_ui_touch onfw_aarch64_qemu_ui_touch_decl
#import "../engine/aarch64_qemu_ui.h"
#undef qemu_ios_ui_attach
#undef qemu_ios_ui_touch

static NSString * const ONFModernErrorDomain = @"com.fengluoxiao.oldnewios.firmware.aarch64";

typedef int (*ONFModernRunFunction)(int, char **);
typedef void (*ONFModernBindFunction)(struct onios_aarch64_host *);
typedef int (*ONFModernCancelJITFunction)(void);
typedef int (*ONFModernHostCreateFunction)(const struct onios_aarch64_host_config *,
                                           struct onios_aarch64_host **);
typedef void (*ONFModernHostDestroyFunction)(struct onios_aarch64_host *);
typedef enum onios_aarch64_host_state (*ONFModernHostStateFunction)(
    const struct onios_aarch64_host *);
typedef int (*ONFModernHostExitFunction)(const struct onios_aarch64_host *);
typedef int (*ONFModernHostErrorFunction)(const struct onios_aarch64_host *);
typedef int (*ONFModernDisplayInfoFunction)(uint32_t *, uint32_t *, uint32_t *, uint32_t *);
typedef int (*ONFModernFrameCopyFunction)(void *, size_t, uint32_t *, uint32_t *,
                                          uint32_t *, uint32_t *);
typedef int (*ONFModernTouchFunction)(unsigned, enum onios_aarch64_touch_action,
                                      uint16_t, uint16_t);
typedef int (*ONFModernTabletFunction)(enum onios_aarch64_tablet_action,
                                       uint16_t, uint16_t);
typedef int (*ONFModernSimpleUIFunction)(void);

typedef struct {
    ONFModernRunFunction run;
    ONFModernBindFunction bind;
    ONFModernCancelJITFunction cancelJITStart;
    ONFModernHostCreateFunction hostCreate;
    ONFModernHostDestroyFunction hostDestroy;
    ONFModernHostStateFunction hostState;
    ONFModernHostExitFunction hostExit;
    ONFModernHostErrorFunction hostError;
    ONFModernDisplayInfoFunction displayInfo;
    ONFModernFrameCopyFunction copyFrame;
    ONFModernTouchFunction touch;
    ONFModernTabletFunction tablet;
    ONFModernSimpleUIFunction home;
    ONFModernSimpleUIFunction pause;
    ONFModernSimpleUIFunction resume;
    ONFModernSimpleUIFunction shutdown;
} ONFModernAPI;

@class ONFModernBackend;

@interface ONFModernBackend : NSObject
@property(nonatomic) NSInteger maximumContacts;
@property(nonatomic) BOOL debuggerAttached;
@property(nonatomic, copy) void (^stateChanged)(enum onios_aarch64_host_state state);
@property(nonatomic, copy) void (^stopped)(NSError *error);
- (instancetype)initWithDebuggerAttached:(BOOL)attached;
- (BOOL)startWithArguments:(NSArray<NSString *> *)arguments error:(NSError **)error;
- (BOOL)isJITPrepared;
- (BOOL)cancelPendingJITStart;
- (BOOL)isReady;
- (BOOL)isRunning;
- (BOOL)displayInfoWidth:(uint32_t *)width height:(uint32_t *)height
                  stride:(uint32_t *)stride serial:(uint32_t *)serial;
- (int)copyFrameInto:(void *)destination capacity:(size_t)capacity
                width:(uint32_t *)width height:(uint32_t *)height
               stride:(uint32_t *)stride serial:(uint32_t *)serial;
- (BOOL)touchSlot:(unsigned)slot action:(enum onios_aarch64_touch_action)action
      normalizedX:(double)x normalizedY:(double)y;
- (BOOL)tabletAction:(enum onios_aarch64_tablet_action)action
         normalizedX:(double)x normalizedY:(double)y;
- (BOOL)home;
- (BOOL)pause;
- (BOOL)resume;
- (BOOL)shutdown;
- (void)executeOnVMThread;
@end

typedef struct {
    void *handle;
    ONFModernAPI api;
    struct onios_aarch64_host *bridge;
    pthread_mutex_t lock;
    atomic_bool running;
    atomic_bool ready;
    atomic_bool jitPrepared;
    BOOL started;
    __unsafe_unretained ONFModernBackend *owner;
    char consoleLine[1024];
    size_t consoleLength;
} ONFModernSession;

static NSError *ONFModernFailure(NSString *message, NSString *detail, NSInteger code)
{
    NSMutableDictionary *info = [@{NSLocalizedDescriptionKey: message} mutableCopy];
    if (detail.length) info[NSLocalizedFailureReasonErrorKey] = detail;
    return [NSError errorWithDomain:ONFModernErrorDomain code:code userInfo:info];
}

static BOOL ONFModernReadInteger(id value, long long low, long long high,
                                 long long *result)
{
    if (![value isKindOfClass:NSNumber.class] ||
        CFGetTypeID((__bridge CFTypeRef)value) == CFBooleanGetTypeID()) return NO;
    double number = [value doubleValue];
    if (!isfinite(number) || floor(number) != number ||
        number < (double)low || number > (double)high) return NO;
    if (result) *result = (long long)number;
    return YES;
}

static BOOL ONFModernSafeRelativePath(id value)
{
    if (![value isKindOfClass:NSString.class] || ![(NSString *)value length]) return NO;
    NSString *path = value;
    if ([path hasPrefix:@"/"] || [path containsString:@","] || [path containsString:@":"]) return NO;
    if ([path rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) return NO;
    for (NSString *part in path.pathComponents) {
        if (!part.length || [part isEqual:@"."] || [part isEqual:@".."] || [part isEqual:@"/"]) return NO;
    }
    return YES;
}

static NSURL *ONFModernComponent(NSURL *root, id relative, BOOL directory,
                                 NSError **error)
{
    if (!ONFModernSafeRelativePath(relative)) {
        if (error) *error = ONFModernFailure(@"AArch64 固件路径无效",
            @"路径必须位于固件目录内，且不能包含逗号、冒号或控制字符", 11);
        return nil;
    }
    NSFileManager *manager = NSFileManager.defaultManager;
    NSURL *current = root;
    for (NSString *part in [(NSString *)relative pathComponents]) {
        current = [current URLByAppendingPathComponent:part];
        NSDictionary *attributes = [manager attributesOfItemAtPath:current.path error:error];
        if (!attributes) return nil;
        if ([attributes[NSFileType] isEqual:NSFileTypeSymbolicLink]) {
            if (error) *error = ONFModernFailure(@"AArch64 固件不能包含符号链接",
                current.lastPathComponent, 12);
            return nil;
        }
    }
    BOOL isDirectory = NO;
    if (![manager fileExistsAtPath:current.path isDirectory:&isDirectory] ||
        isDirectory != directory) {
        if (error) *error = ONFModernFailure(@"AArch64 固件组件类型不正确",
            [(NSString *)relative copy], 13);
        return nil;
    }
    return current;
}

static BOOL ONFModernValidateDiskInput(NSURL *url, NSString *label, NSError **error)
{
    NSFileHandle *handle = [NSFileHandle fileHandleForReadingAtPath:url.path];
    NSData *magic = [handle readDataOfLength:4];
    [handle closeFile];
    if (magic.length == 4 && memcmp(magic.bytes, "AEA1", 4) == 0) {
        if (error) *error = ONFModernFailure([NSString stringWithFormat:@"%@ 仍是 AEA1 加密卷", label],
            @"先完成 Apple WKMS/AEA 解密并验证所得 DMG，再开始 QEMU；不会把密文交给虚拟磁盘驱动", 28);
        return NO;
    }
    if (magic.length < 4) {
        if (error) *error = ONFModernFailure([NSString stringWithFormat:@"%@ 镜像为空或不可读", label], nil, 29);
        return NO;
    }
    return YES;
}

static BOOL ONFModernValidateManifest(NSURL *root, NSDictionary *manifest,
                                      NSError **error)
{
    if (![root isFileURL] || ![manifest isKindOfClass:NSDictionary.class]) {
        if (error) *error = ONFModernFailure(@"AArch64 固件清单无效", nil, 20);
        return NO;
    }
    if (![manifest[@"format"] isEqual:@2] || ![manifest[@"backend"] isEqual:@"aarch64-qemu-virt"]) {
        if (error) *error = ONFModernFailure(@"不支持的 AArch64 固件版本或后端", nil, 21);
        return NO;
    }
    for (NSString *key in @[@"name", @"osVersion", @"machine"]) {
        if (![manifest[key] isKindOfClass:NSString.class] || ![manifest[key] length]) {
            if (error) *error = ONFModernFailure(@"AArch64 固件清单缺少文本字段", key, 22);
            return NO;
        }
    }
    NSString *machine = manifest[@"machine"];
    if (!([machine hasPrefix:@"iPad"] || [machine hasPrefix:@"iPhone"])) {
        if (error) *error = ONFModernFailure(@"AArch64 设备机型无效", machine, 23);
        return NO;
    }
    NSDictionary *files = manifest[@"files"];
    NSSet *required = [NSSet setWithArray:@[@"firmware", @"variables", @"esp", @"os", @"systemOS"]];
    if (![files isKindOfClass:NSDictionary.class] ||
        ![[NSSet setWithArray:files.allKeys] isEqualToSet:required]) {
        if (error) *error = ONFModernFailure(@"AArch64 固件文件清单不完整或包含未知项", nil, 24);
        return NO;
    }
    NSURL *firmware = ONFModernComponent(root, files[@"firmware"], NO, error);
    NSURL *variables = ONFModernComponent(root, files[@"variables"], NO, error);
    NSURL *esp = ONFModernComponent(root, files[@"esp"], YES, error);
    NSURL *os = ONFModernComponent(root, files[@"os"], NO, error);
    NSURL *systemOS = ONFModernComponent(root, files[@"systemOS"], NO, error);
    if (!firmware || !variables || !esp || !os || !systemOS) return NO;
    NSDictionary *fa = [NSFileManager.defaultManager attributesOfItemAtPath:firmware.path error:error];
    NSDictionary *va = [NSFileManager.defaultManager attributesOfItemAtPath:variables.path error:error];
    NSDictionary *oa = [NSFileManager.defaultManager attributesOfItemAtPath:os.path error:error];
    NSDictionary *sa = [NSFileManager.defaultManager attributesOfItemAtPath:systemOS.path error:error];
    if (!fa || !va || !oa || !sa) return NO;
    unsigned long long firmwareSize = [fa[NSFileSize] unsignedLongLongValue];
    unsigned long long variablesSize = [va[NSFileSize] unsignedLongLongValue];
    if (firmwareSize < 1024 || firmwareSize > 64ull * 1024 * 1024 ||
        variablesSize != firmwareSize || [oa[NSFileSize] unsignedLongLongValue] == 0 ||
        [sa[NSFileSize] unsignedLongLongValue] == 0) {
        if (error) *error = ONFModernFailure(@"AArch64 固件文件大小不符合要求",
            @"UEFI code/variables 必须等大且不超过 64 MiB，OS/SystemOS 必须非空", 25);
        return NO;
    }
    if (!ONFModernValidateDiskInput(os, @"OS", error) ||
        !ONFModernValidateDiskInput(systemOS, @"SystemOS", error)) return NO;
    long long memory = 6144, tb = 256, width = 1376, height = 1024, contacts = 10;
    if ((manifest[@"memoryMiB"] && !ONFModernReadInteger(manifest[@"memoryMiB"], 2048, 12288, &memory)) ||
        (manifest[@"tbSizeMiB"] && !ONFModernReadInteger(manifest[@"tbSizeMiB"], 64, 1024, &tb))) {
        if (error) *error = ONFModernFailure(@"AArch64 内存或翻译缓存配置无效", nil, 26);
        return NO;
    }
    id display = manifest[@"display"] ?: @{};
    if (![display isKindOfClass:NSDictionary.class] ||
        (display[@"width"] && !ONFModernReadInteger(display[@"width"], 320, 4096, &width)) ||
        (display[@"height"] && !ONFModernReadInteger(display[@"height"], 320, 4096, &height)) ||
        (display[@"maximumContacts"] && !ONFModernReadInteger(display[@"maximumContacts"], 1, 10, &contacts)) ||
        (width % 16) != 0 || (unsigned long long)width * (unsigned long long)height * 4 > 64ull * 1024 * 1024) {
        if (error) *error = ONFModernFailure(@"AArch64 显示或触控配置无效",
            @"宽高需为 320...4096、宽为 16 的倍数，最多 10 触点，帧不超过 64 MiB", 27);
        return NO;
    }
    return YES;
}

static NSURL *ONFModernRuntimeVariables(NSURL *root, NSURL *templateURL,
                                        unsigned long long expectedSize,
                                        NSError **error)
{
    NSFileManager *manager = NSFileManager.defaultManager;
    NSURL *directory = [root URLByAppendingPathComponent:@".firmware-runtime" isDirectory:YES];
    NSDictionary *attributes = [manager attributesOfItemAtPath:directory.path error:nil];
    if (attributes && ([attributes[NSFileType] isEqual:NSFileTypeSymbolicLink] ||
                       ![attributes[NSFileType] isEqual:NSFileTypeDirectory])) {
        if (error) *error = ONFModernFailure(@"AArch64 运行目录类型无效", nil, 31);
        return nil;
    }
    if (!attributes && ![manager createDirectoryAtURL:directory withIntermediateDirectories:NO
                                            attributes:nil error:error]) return nil;
    NSURL *live = [directory URLByAppendingPathComponent:@"uefi-vars.fd"];
    NSDictionary *liveAttributes = [manager attributesOfItemAtPath:live.path error:nil];
    if (liveAttributes) {
        if ([liveAttributes[NSFileType] isEqual:NSFileTypeSymbolicLink] ||
            ![liveAttributes[NSFileType] isEqual:NSFileTypeRegular] ||
            [liveAttributes[NSFileSize] unsignedLongLongValue] != expectedSize) {
            if (error) *error = ONFModernFailure(@"AArch64 UEFI 变量副本损坏",
                @"删除 .firmware-runtime/uefi-vars.fd 后可从模板重新生成", 32);
            return nil;
        }
        return live;
    }
    NSURL *temporary = [directory URLByAppendingPathComponent:
        [@"." stringByAppendingString:NSUUID.UUID.UUIDString]];
    if (![manager copyItemAtURL:templateURL toURL:temporary error:error]) return nil;
    if (![manager setAttributes:@{NSFilePosixPermissions: @0600}
                   ofItemAtPath:temporary.path error:error]) {
        [manager removeItemAtURL:temporary error:nil];
        return nil;
    }
    // A concurrent import cannot create the same UUID file.  If another
    // process populated the persistent copy first, keep its committed bytes.
    if ([manager fileExistsAtPath:live.path]) {
        [manager removeItemAtURL:temporary error:nil];
        return live;
    }
    if (![manager moveItemAtURL:temporary toURL:live error:error]) {
        [manager removeItemAtURL:temporary error:nil];
        return nil;
    }
    return live;
}

static NSString *ONFModernBlockdev(NSString *node, NSString *format,
                                   NSString *path, NSError **error)
{
    NSDictionary *nodeDescription = @{
        @"driver": format,
        @"node-name": node,
        @"read-only": @YES,
        @"file": @{@"driver": @"file", @"filename": path,
                   @"read-only": @YES, @"locking": @"off"},
    };
    NSData *data = [NSJSONSerialization dataWithJSONObject:nodeDescription
                                                    options:0 error:error];
    return data ? [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] : nil;
}

static NSArray<NSString *> *ONFModernQEMUArguments(NSURL *root,
                                                    NSDictionary *manifest,
                                                    NSError **error)
{
    if (!ONFModernValidateManifest(root, manifest, error)) return nil;
    NSDictionary *files = manifest[@"files"];
    NSURL *firmware = [root URLByAppendingPathComponent:files[@"firmware"]];
    NSURL *variables = [root URLByAppendingPathComponent:files[@"variables"]];
    NSURL *esp = [root URLByAppendingPathComponent:files[@"esp"]];
    NSURL *os = [root URLByAppendingPathComponent:files[@"os"]];
    NSURL *systemOS = [root URLByAppendingPathComponent:files[@"systemOS"]];
    NSDictionary *fa = [NSFileManager.defaultManager attributesOfItemAtPath:firmware.path error:error];
    if (!fa) return nil;
    NSURL *runtime = ONFModernRuntimeVariables(root, variables,
        [fa[NSFileSize] unsignedLongLongValue], error);
    if (!runtime) return nil;
    long long memory = 6144, tb = 256, width = 1376, height = 1024;
    if (manifest[@"memoryMiB"]) ONFModernReadInteger(manifest[@"memoryMiB"], 2048, 12288, &memory);
    if (manifest[@"tbSizeMiB"]) ONFModernReadInteger(manifest[@"tbSizeMiB"], 64, 1024, &tb);
    NSDictionary *display = manifest[@"display"] ?: @{};
    if (display[@"width"]) ONFModernReadInteger(display[@"width"], 320, 4096, &width);
    if (display[@"height"]) ONFModernReadInteger(display[@"height"], 320, 4096, &height);
    // IPSW OS and SystemOS members are UDIF containers. AEA decryption (when
    // present) restores the original DMG wrapper; it does not turn the image
    // into a raw APFS disk. QEMU's DMG driver exposes logical sectors and uses
    // the iOS Compression shim for the IPSW's LZFSE-compressed chunks.
    NSString *osBlockdev = ONFModernBlockdev(@"os", @"dmg", os.path, error);
    NSString *systemBlockdev = ONFModernBlockdev(@"systemos", @"dmg", systemOS.path, error);
    if (!osBlockdev || !systemBlockdev) return nil;
    return @[
        @"OldNewFirmware",
        @"-M", @"virt,virtualization=off,secure=off,gic-version=3",
        @"-accel", [NSString stringWithFormat:@"tcg,thread=multi,tb-size=%lld", tb],
        @"-cpu", @"cortex-a710", @"-m", [NSString stringWithFormat:@"%lldM", memory],
        @"-smp", @"1",
        @"-drive", [@"if=pflash,format=raw,readonly=on,file=" stringByAppendingString:firmware.path],
        @"-drive", [@"if=pflash,format=raw,file=" stringByAppendingString:runtime.path],
        @"-drive", [@"if=none,id=esp,format=raw,readonly=on,file=fat:" stringByAppendingString:esp.path],
        @"-device", @"virtio-blk-pci,drive=esp",
        @"-device", @"ramfb", @"-device", @"qemu-xhci", @"-device", @"usb-kbd",
        @"-global", @"virtio-mmio.force-legacy=false",
        @"-blockdev", osBlockdev, @"-device", @"virtio-blk-device,drive=os",
        @"-blockdev", systemBlockdev, @"-device", @"virtio-blk-device,drive=systemos",
        @"-device", @"virtio-tablet-device", @"-device", @"virtio-multitouch-device",
        @"-device", @"virtio-keyboard-device",
        @"-fw_cfg", [NSString stringWithFormat:@"name=opt/org.unixnu/ramfb-size,string=%lldx%lld", width, height],
        @"-display", @"none", @"-monitor", @"none", @"-serial", @"none",
        @"-audio", @"driver=none", @"-nic", @"none", @"-no-reboot",
    ];
}

static void *ONFModernLookup(void *handle, const char *name, NSError **error)
{
    dlerror();
    void *symbol = dlsym(handle, name);
    const char *problem = dlerror();
    if (!symbol && error) {
        *error = ONFModernFailure(@"AArch64 引擎缺少宿主接口", [NSString stringWithFormat:@"%s: %s",
            name, problem ?: "symbol not found"], 40);
    }
    return symbol;
}

static BOOL ONFModernLoadAPI(ONFModernSession *session, NSString *path, NSError **error)
{
    void *handle = dlopen(path.fileSystemRepresentation, RTLD_NOW | RTLD_LOCAL);
    if (!handle) {
        const char *problem = dlerror();
        if (error) *error = ONFModernFailure(@"无法加载 AArch64 引擎",
            problem ? [NSString stringWithUTF8String:problem] : path, 41);
        return NO;
    }
    ONFModernAPI api = {0};
#define ONFW_LOAD(field, type, name) do { \
    void *symbol = ONFModernLookup(handle, name, error); \
    if (!symbol) { dlclose(handle); return NO; } \
    api.field = (type)symbol; \
} while (0)
    void *runSymbol = ONFModernLookup(handle, "onios_aarch64_run", NULL);
    if (!runSymbol) runSymbol = ONFModernLookup(handle, "qemu_ios_main", error);
    if (!runSymbol) { dlclose(handle); return NO; }
    api.run = (ONFModernRunFunction)runSymbol;
    ONFW_LOAD(bind, ONFModernBindFunction, "qemu_ios_bind_host_bridge");
    ONFW_LOAD(cancelJITStart, ONFModernCancelJITFunction, "qemu_ios_cancel_jit_start");
    ONFW_LOAD(hostCreate, ONFModernHostCreateFunction, "onios_aarch64_host_create");
    ONFW_LOAD(hostDestroy, ONFModernHostDestroyFunction, "onios_aarch64_host_destroy");
    ONFW_LOAD(hostState, ONFModernHostStateFunction, "onios_aarch64_host_state");
    ONFW_LOAD(hostExit, ONFModernHostExitFunction, "onios_aarch64_host_exit_status");
    ONFW_LOAD(hostError, ONFModernHostErrorFunction, "onios_aarch64_host_error");
    ONFW_LOAD(displayInfo, ONFModernDisplayInfoFunction, "qemu_ios_ui_display_info");
    ONFW_LOAD(copyFrame, ONFModernFrameCopyFunction, "qemu_ios_ui_copy_frame");
    ONFW_LOAD(touch, ONFModernTouchFunction, "qemu_ios_ui_touch");
    ONFW_LOAD(tablet, ONFModernTabletFunction, "qemu_ios_ui_tablet_touch");
    ONFW_LOAD(home, ONFModernSimpleUIFunction, "qemu_ios_ui_home");
    ONFW_LOAD(pause, ONFModernSimpleUIFunction, "qemu_ios_ui_pause");
    ONFW_LOAD(resume, ONFModernSimpleUIFunction, "qemu_ios_ui_resume");
    ONFW_LOAD(shutdown, ONFModernSimpleUIFunction, "qemu_ios_ui_shutdown");
#undef ONFW_LOAD
    session->handle = handle;
    session->api = api;
    return YES;
}

static void ONFModernConsoleByte(void *opaque, uint8_t byte)
{
    ONFModernSession *session = (ONFModernSession *)opaque;
    pthread_mutex_lock(&session->lock);
    session->consoleLine[session->consoleLength++] = (char)byte;
    if (byte == '\n' || session->consoleLength == sizeof(session->consoleLine)) {
        fwrite(session->consoleLine, 1, session->consoleLength, stderr);
        if (session->consoleLine[session->consoleLength - 1] != '\n') fputc('\n', stderr);
        fflush(stderr);
        session->consoleLength = 0;
    }
    pthread_mutex_unlock(&session->lock);
}

static void ONFModernStateChanged(void *opaque, enum onios_aarch64_host_state state)
{
    ONFModernSession *session = (ONFModernSession *)opaque;
    atomic_store_explicit(&session->running,
        state == ONIOS_AARCH64_HOST_RUNNING, memory_order_release);
    atomic_store_explicit(&session->ready,
        state == ONIOS_AARCH64_HOST_RUNNING, memory_order_release);
    if (state == ONIOS_AARCH64_HOST_READY || state == ONIOS_AARCH64_HOST_RUNNING) {
        atomic_store_explicit(&session->jitPrepared, true, memory_order_release);
    }
    ONFModernBackend *owner = session->owner;
    if (!owner) return;
    void (^callback)(enum onios_aarch64_host_state) = owner.stateChanged;
    if (!callback) return;
    dispatch_async(dispatch_get_main_queue(), ^{ callback(state); });
}

static void *ONFModernVMThreadEntry(void *opaque);

@implementation ONFModernBackend {
    ONFModernSession *_session;
    NSArray<NSString *> *_arguments;
}

- (instancetype)init { return [self initWithDebuggerAttached:NO]; }
- (instancetype)initWithDebuggerAttached:(BOOL)attached
{
    if (!(self = [super init])) return nil;
    _debuggerAttached = attached;
    _maximumContacts = 10;
    _session = calloc(1, sizeof(*_session));
    if (!_session) return nil;
    pthread_mutex_init(&_session->lock, NULL);
    atomic_init(&_session->running, false);
    atomic_init(&_session->ready, false);
    atomic_init(&_session->jitPrepared, false);
    return self;
}
- (void)dealloc
{
    if (_session) {
        pthread_mutex_destroy(&_session->lock);
        free(_session);
    }
}
- (BOOL)loadLibraryError:(NSError **)error
{
    NSMutableArray<NSString *> *paths = [NSMutableArray array];
    NSURL *frameworks = [NSBundle.mainBundle.bundleURL
        URLByAppendingPathComponent:@"Frameworks" isDirectory:YES];
    [paths addObject:[frameworks URLByAppendingPathComponent:@"libAArch64System.dylib"].path];
    NSURL *privateFrameworks = NSBundle.mainBundle.privateFrameworksURL;
    if (privateFrameworks) {
        [paths addObject:[privateFrameworks URLByAppendingPathComponent:@"libAArch64System.dylib"].path];
    }
    NSString *last = nil;
    for (NSString *path in paths) {
        BOOL directory = NO;
        if (![NSFileManager.defaultManager fileExistsAtPath:path isDirectory:&directory] ||
            directory) continue;
        NSError *problem = nil;
        if (ONFModernLoadAPI(_session, path, &problem)) return YES;
        last = problem.localizedDescription ?: problem.localizedFailureReason;
    }
    if (error) *error = ONFModernFailure(@"AArch64 引擎尚未打包到应用",
        last ?: @"Frameworks/libAArch64System.dylib 不存在", 42);
    return NO;
}

- (BOOL)startWithArguments:(NSArray<NSString *> *)arguments error:(NSError **)error
{
    if (!arguments.count) {
        if (error) *error = ONFModernFailure(@"AArch64 启动参数为空", nil, 50);
        return NO;
    }
    pthread_mutex_lock(&_session->lock);
    if (_session->started) {
        pthread_mutex_unlock(&_session->lock);
        if (error) *error = ONFModernFailure(@"AArch64 引擎已启动", nil, 51);
        return NO;
    }
    _session->started = YES;
    pthread_mutex_unlock(&_session->lock);
    if (![self loadLibraryError:error]) goto failed;
    BOOL debuggerAttached = self.debuggerAttached;
#if TARGET_OS_SIMULATOR
    // Simulator apps are signed for executable memory by the host runtime.
    debuggerAttached = YES;
#endif
    if (!debuggerAttached) {
        if (error) *error = ONFModernFailure(@"AArch64 TCG 需要已附加的 StikDebug",
            @"QEMU 尚未创建 TCG 区域；未准备的客体不会执行", 52);
        goto failed;
    }
#if !TARGET_OS_SIMULATOR
    if (!ONFStikDebugDebuggerAttached()) {
        if (error) *error = ONFModernFailure(@"StikDebug 已脱离宿主进程",
            @"已取消本次 QEMU 启动，不会执行客体指令", 52);
        goto failed;
    }
#endif
    struct onios_aarch64_host_config config = {
        .translator_uses_jit = true,
        // TCG creates its real executable region on the VM thread. Its
        // prepare+detach callback sets this gate only after the debugger has
        // handled the universal.js breakpoints.
        .jit_ready = false,
        .full_system = true,
        .console = ONFModernConsoleByte,
        .state_changed = ONFModernStateChanged,
        .opaque = _session,
    };
    int result = _session->api.hostCreate(&config, &_session->bridge);
    if (result || !_session->bridge) {
        if (error) *error = ONFModernFailure(@"无法创建 AArch64 宿主桥",
            [NSString stringWithFormat:@"error=%d", result], 53);
        goto failed;
    }
    _session->owner = self;
    _session->api.bind(_session->bridge);
    _arguments = [arguments copy];
    pthread_attr_t attributes;
    result = pthread_attr_init(&attributes);
    BOOL attributesInitialized = result == 0;
    if (!result) result = pthread_attr_setstacksize(&attributes, 8 * 1024 * 1024);
    if (!result) result = pthread_attr_setdetachstate(&attributes, PTHREAD_CREATE_DETACHED);
    pthread_t thread;
    void *context = (__bridge_retained void *)self;
    if (!result) result = pthread_create(&thread, &attributes, ONFModernVMThreadEntry, context);
    if (attributesInitialized) pthread_attr_destroy(&attributes);
    if (result) {
        CFBridgingRelease(context);
        if (error) *error = ONFModernFailure(@"无法创建 AArch64 执行线程", nil, 55);
        goto failed;
    }
    return YES;

failed:
    pthread_mutex_lock(&_session->lock);
    if (_session->bridge && _session->api.hostDestroy) {
        if (_session->api.bind) _session->api.bind(NULL);
        _session->api.hostDestroy(_session->bridge);
    }
    _session->bridge = NULL;
    if (_session->handle) dlclose(_session->handle);
    _session->handle = NULL;
    memset(&_session->api, 0, sizeof(_session->api));
    _session->owner = nil;
    _session->started = NO;
    _arguments = nil;
    pthread_mutex_unlock(&_session->lock);
    return NO;
}

// Kept as a named C entry because pthread_create cannot adopt a Block ABI.
static void *ONFModernVMThreadEntry(void *opaque)
{
    ONFModernBackend *backend = CFBridgingRelease(opaque);
    @autoreleasepool { [backend executeOnVMThread]; }
    return NULL;
}

- (BOOL)isReady { return atomic_load_explicit(&_session->ready, memory_order_acquire); }
- (BOOL)isRunning { return atomic_load_explicit(&_session->running, memory_order_acquire); }
- (BOOL)isJITPrepared
{
    return atomic_load_explicit(&_session->jitPrepared, memory_order_acquire);
}
- (BOOL)cancelPendingJITStart
{
    pthread_mutex_lock(&_session->lock);
    int (*cancel)(void) = _session->handle ? _session->api.cancelJITStart : NULL;
    int result = cancel ? cancel() : -1;
    pthread_mutex_unlock(&_session->lock);
    return result == 0;
}

- (void)display:(void (^)(ONFModernDisplayInfoFunction function))block
{
    pthread_mutex_lock(&_session->lock);
    ONFModernDisplayInfoFunction function = _session->handle ? _session->api.displayInfo : NULL;
    if (function) block(function);
    pthread_mutex_unlock(&_session->lock);
}

- (BOOL)displayInfoWidth:(uint32_t *)width height:(uint32_t *)height
                  stride:(uint32_t *)stride serial:(uint32_t *)serial
{
    __block int result = -1;
    [self display:^(ONFModernDisplayInfoFunction function) {
        result = function(width, height, stride, serial);
    }];
    return result == 0;
}

- (int)copyFrameInto:(void *)destination capacity:(size_t)capacity
                width:(uint32_t *)width height:(uint32_t *)height
               stride:(uint32_t *)stride serial:(uint32_t *)serial
{
    int result = -1;
    pthread_mutex_lock(&_session->lock);
    ONFModernFrameCopyFunction function = _session->handle ? _session->api.copyFrame : NULL;
    if (function) result = function(destination, capacity, width, height, stride, serial);
    pthread_mutex_unlock(&_session->lock);
    return result;
}

- (BOOL)touchSlot:(unsigned)slot action:(enum onios_aarch64_touch_action)action
      normalizedX:(double)x normalizedY:(double)y
{
    if (slot >= (unsigned)self.maximumContacts || slot >= ONIOS_AARCH64_TOUCH_SLOTS) return NO;
    uint16_t px = (uint16_t)llround(fmin(1, fmax(0, x)) * 65535.0);
    uint16_t py = (uint16_t)llround(fmin(1, fmax(0, y)) * 65535.0);
    pthread_mutex_lock(&_session->lock);
    int result = _session->handle ? _session->api.touch(slot, action, px, py) : -1;
    pthread_mutex_unlock(&_session->lock);
    return result == 0;
}

- (BOOL)tabletAction:(enum onios_aarch64_tablet_action)action
         normalizedX:(double)x normalizedY:(double)y
{
    uint16_t px = (uint16_t)llround(fmin(1, fmax(0, x)) * 65535.0);
    uint16_t py = (uint16_t)llround(fmin(1, fmax(0, y)) * 65535.0);
    pthread_mutex_lock(&_session->lock);
    int result = _session->handle ? _session->api.tablet(action, px, py) : -1;
    pthread_mutex_unlock(&_session->lock);
    return result == 0;
}

- (BOOL)callUIAction:(NSUInteger)action
{
    pthread_mutex_lock(&_session->lock);
    ONFModernSimpleUIFunction function = NULL;
    switch (action) {
    case 0: function = _session->api.home; break;
    case 1: function = _session->api.pause; break;
    case 2: function = _session->api.resume; break;
    case 3: function = _session->api.shutdown; break;
    default: break;
    }
    BOOL success = _session->handle && function && function() == 0;
    pthread_mutex_unlock(&_session->lock);
    return success;
}
- (BOOL)home { return [self callUIAction:0]; }
- (BOOL)pause { return [self callUIAction:1]; }
- (BOOL)resume { return [self callUIAction:2]; }
- (BOOL)shutdown { return [self callUIAction:3]; }

- (void)executeOnVMThread
{
    pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);
    NSArray<NSString *> *arguments = _arguments;
    char **argv = calloc(arguments.count + 1, sizeof(char *));
    for (NSUInteger index = 0; index < arguments.count; index++) {
        argv[index] = strdup(arguments[index].UTF8String);
    }
    int runStatus = -1;
    int bridgeError = -1;
    int guestStatus = -1;
    pthread_mutex_lock(&_session->lock);
    ONFModernAPI api = _session->api;
    struct onios_aarch64_host *bridge = _session->bridge;
    pthread_mutex_unlock(&_session->lock);
    fprintf(stderr, "[MODERN-VM-START] argc=%lu full-system=1 debugger-attached=1 jit-region-pending=1\n",
            (unsigned long)arguments.count);
    runStatus = api.run((int)arguments.count, argv);
    if (_session->consoleLength) {
        fwrite(_session->consoleLine, 1, _session->consoleLength, stderr);
        fputc('\n', stderr);
        _session->consoleLength = 0;
    }
    if (bridge) {
        bridgeError = api.hostError(bridge);
        guestStatus = api.hostExit(bridge);
    }
    for (NSUInteger index = 0; index < arguments.count; index++) free(argv[index]);
    free(argv);
    atomic_store_explicit(&_session->ready, false, memory_order_release);
    atomic_store_explicit(&_session->running, false, memory_order_release);
    NSError *stopError = nil;
    if (runStatus != 0 || bridgeError != 0 || guestStatus != 0) {
        stopError = ONFModernFailure(@"AArch64 系统运行异常",
            [NSString stringWithFormat:@"qemu=%d bridge=%d guest=%d",
             runStatus, bridgeError, guestStatus], 60);
    }
    pthread_mutex_lock(&_session->lock);
    _session->owner = nil;
    if (_session->bridge) api.hostDestroy(_session->bridge);
    _session->bridge = NULL;
    if (_session->handle) dlclose(_session->handle);
    _session->handle = NULL;
    memset(&_session->api, 0, sizeof(_session->api));
    pthread_mutex_unlock(&_session->lock);
    void (^stopped)(NSError *) = self.stopped;
    if (stopped) dispatch_async(dispatch_get_main_queue(), ^{ stopped(stopError); });
}
@end

#endif
