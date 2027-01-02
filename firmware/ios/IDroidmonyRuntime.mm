// SPDX-License-Identifier: GPL-2.0-or-later
#import "IDroidmonyRuntime.h"
#import "HostRuntimeStatus.h"
#import "HostBatteryStatus.h"
#import "HostBatteryWire.h"
#import "IKernelPanelBridge.h"

#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <UIKit/UIKit.h>
#include <TargetConditionals.h>
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <mach/mach.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <unistd.h>

#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdarg>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <mutex>
#include <thread>

namespace {

static void IDroidmonyLog(const char *format, ...) {
    fputs("[IDROIDMONTY] ", stderr);
    va_list arguments;
    va_start(arguments, format);
    vfprintf(stderr, format, arguments);
    va_end(arguments);
    fputc('\n', stderr);
    fflush(stderr);
}

static NSError *IDroidmonyError(NSInteger code, NSString *message) {
    return [NSError errorWithDomain:ONFIDroidmonyErrorDomain code:code
                           userInfo:@{NSLocalizedDescriptionKey: message}];
}

struct DmDisk {
    const char *name;
    const char *path;
    int readonly;
};

struct DmLayer {
    void *at;
    size_t size;
    uint64_t key;
    uint32_t row, format, flags, color;
    int32_t dst[4], crop[4];
    float alpha;
};

typedef void (*DmPicture)(void *, const uint8_t *, uint32_t, uint32_t, uint32_t);
typedef void (*DmLayers)(void *, uint64_t, const DmLayer *, uint32_t, uint32_t,
                         uint32_t);

struct DmConfig {
    const char *kernel, *initrd, *words;
    DmDisk disk[12];
    int disks;
    int cpus, memory;
    uint32_t width, height;
    void *ram;
    void *jit_rx, *jit_rw;
    size_t jit;
    const char *ports[3];
    const char *serial;
    DmPicture picture;
    void *me;
    DmLayers layers;
    const char *vulkan;
    int apart;
    int stats;
};

static_assert(offsetof(DmConfig, disk) == 24);
static_assert(offsetof(DmConfig, cpus) == 316);
static_assert(offsetof(DmConfig, ram) == 336);
static_assert(offsetof(DmConfig, ports) == 368);
static_assert(offsetof(DmConfig, picture) == 400);
static_assert(offsetof(DmConfig, layers) == 416);
static_assert(offsetof(DmConfig, apart) == 432);
static_assert(sizeof(DmConfig) == 440);

struct IDroidmonyEngine {
    void *handle = nullptr;
    const char *(*create)(const DmConfig *) = nullptr;
    int (*run)(void) = nullptr;
    void (*stop)(void) = nullptr;
    void (*hold)(int) = nullptr;
    void (*heat)(int) = nullptr;
    void (*shown)(uint64_t, int) = nullptr;
    void *(*shared)(uint32_t, size_t *) = nullptr;
    const char *(*jit)(size_t, void **, void **) = nullptr;
    void *(*apart)(size_t) = nullptr;
    bool keepLoaded = false;

    ~IDroidmonyEngine() {
        if (handle && !keepLoaded) dlclose(handle);
    }
};

enum class IDroidmonyVulkanStatus {
    Disabled, Waiting, DriverUnavailable, ApertureRejected, DriverPassedToEngine,
};

#if !TARGET_OS_SIMULATOR
static BOOL IDroidmonyMetalApertureWorks(IDroidmonyEngine *engine,
                                        BOOL useApart, NSString **failure) {
    const size_t bytes = 1ULL << 20;
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    id<MTLCommandQueue> queue = [device newCommandQueue];
    id<MTLBuffer> deviceBuffer = [device newBufferWithLength:bytes
        options:MTLResourceStorageModeShared];
    if (!queue || !deviceBuffer) {
        if (failure) *failure = @"Metal 无法创建共享读回缓冲区。";
        return NO;
    }
    vm_address_t address = 0;
    if (useApart) {
        address = reinterpret_cast<vm_address_t>(engine->apart(bytes));
    } else if (vm_allocate(mach_task_self(), &address, bytes, VM_FLAGS_ANYWHERE) != KERN_SUCCESS) {
        address = 0;
    }
    if (!address) {
        if (failure) *failure = @"无法分配 1 MiB GPU 共享测试内存。";
        return NO;
    }
    id<MTLBuffer> source = [device newBufferWithBytesNoCopy:reinterpret_cast<void *>(address)
        length:bytes options:MTLResourceStorageModeShared
        deallocator:^(void *pointer, NSUInteger length) {
            vm_deallocate(mach_task_self(), reinterpret_cast<vm_address_t>(pointer), length);
        }];
    if (!source) {
        vm_deallocate(mach_task_self(), address, bytes);
        if (failure) *failure = @"Metal 无法导入 1 MiB iDroidmony 共享内存。";
        return NO;
    }
    const size_t words = bytes / sizeof(uint32_t);
    const size_t halfBytes = bytes / 2;
    const size_t halfWords = words / 2;
    uint32_t *sharedWords = static_cast<uint32_t *>(source.contents);
    uint32_t *deviceWords = static_cast<uint32_t *>(deviceBuffer.contents);
    for (size_t index = 0; index < halfWords; ++index)
        sharedWords[index] = (uint32_t)index * 16777619u;
    for (size_t index = halfWords; index < words; ++index)
        deviceWords[index] = 0xA55A0000u ^ static_cast<uint32_t>(index);
    id<MTLCommandBuffer> command = [queue commandBuffer];
    id<MTLBlitCommandEncoder> first = [command blitCommandEncoder];
    if (!first) {
        if (failure) *failure = @"Metal 无法创建共享内存正向读回命令。";
        return NO;
    }
    [first copyFromBuffer:source sourceOffset:0 toBuffer:deviceBuffer destinationOffset:0
                     size:halfBytes];
    [first endEncoding];
    id<MTLBlitCommandEncoder> second = [command blitCommandEncoder];
    if (!second) {
        if (failure) *failure = @"Metal 无法创建共享内存反向写入命令。";
        return NO;
    }
    [second copyFromBuffer:deviceBuffer sourceOffset:halfBytes toBuffer:source
        destinationOffset:0 size:halfBytes];
    [second endEncoding];
    dispatch_semaphore_t completion = dispatch_semaphore_create(0);
    [command addCompletedHandler:^(id<MTLCommandBuffer> completed) {
        (void)completed;
        dispatch_semaphore_signal(completion);
    }];
    [command commit];
    if (dispatch_semaphore_wait(completion,
        dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC)) != 0) {
        if (failure) *failure = @"Metal 共享内存测试在 3 秒内未完成。";
        return NO;
    }
    if (command.status != MTLCommandBufferStatusCompleted) {
        if (failure) *failure = command.error.localizedDescription ?:
            @"Metal 共享内存双向读写命令未完成。";
        return NO;
    }
    sharedWords = static_cast<uint32_t *>(source.contents);
    deviceWords = static_cast<uint32_t *>(deviceBuffer.contents);
    for (size_t index = 0; index < halfWords; ++index) {
        const uint32_t expected = (uint32_t)index * 16777619u;
        if (deviceWords[index] != expected || sharedWords[index] !=
            (0xA55A0000u ^ static_cast<uint32_t>(halfWords + index))) {
            if (failure) *failure = @"Metal 共享内存双向读回与写入校验失败。";
            return NO;
        }
    }
    return YES;
}
#endif

static bool LoadSymbol(void *handle, const char *name, void **destination) {
    dlerror();
    void *symbol = dlsym(handle, name);
    if (!symbol) {
        IDroidmonyLog("missing symbol %s: %s", name,
                      dlerror() ?: "unknown dynamic loader error");
        return false;
    }
    *destination = symbol;
    return true;
}

static std::unique_ptr<IDroidmonyEngine> LoadEngine(NSString *path) {
    auto engine = std::make_unique<IDroidmonyEngine>();
    engine->handle = dlopen(path.fileSystemRepresentation, RTLD_NOW | RTLD_LOCAL);
    if (!engine->handle) {
        IDroidmonyLog("dlopen failed path=%s error=%s", path.fileSystemRepresentation,
                      dlerror() ?: "unknown");
        return nullptr;
    }
    if (!LoadSymbol(engine->handle, "dm_create",
                    reinterpret_cast<void **>(&engine->create)) ||
        !LoadSymbol(engine->handle, "dm_run",
                    reinterpret_cast<void **>(&engine->run)) ||
        !LoadSymbol(engine->handle, "dm_stop",
                    reinterpret_cast<void **>(&engine->stop)) ||
        !LoadSymbol(engine->handle, "dm_hold",
                    reinterpret_cast<void **>(&engine->hold)) ||
        !LoadSymbol(engine->handle, "dm_heat",
                    reinterpret_cast<void **>(&engine->heat)) ||
        !LoadSymbol(engine->handle, "dm_shown",
                    reinterpret_cast<void **>(&engine->shown)) ||
        !LoadSymbol(engine->handle, "dm_shared",
                    reinterpret_cast<void **>(&engine->shared)) ||
        !LoadSymbol(engine->handle, "dm_jit",
                    reinterpret_cast<void **>(&engine->jit)) ||
        !LoadSymbol(engine->handle, "dm_apart",
                    reinterpret_cast<void **>(&engine->apart))) {
        return nullptr;
    }
    return engine;
}

static BOOL RegularReadableFile(NSURL *url) {
    if (!url.isFileURL || !url.path.isAbsolutePath) return NO;
    struct stat attributes = {};
    return lstat(url.fileSystemRepresentation, &attributes) == 0 &&
           S_ISREG(attributes.st_mode) && attributes.st_size > 0 &&
           access(url.fileSystemRepresentation, R_OK) == 0;
}

#if !TARGET_OS_SIMULATOR
static NSString *IDroidmonyHostVulkanDriverPath(NSString **failure) {
    if (@available(iOS 26.0, *)) {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (device && [device supportsFamily:MTLGPUFamilyMetal4]) {
            NSURL *driverURL = [NSBundle.mainBundle.bundleURL
                URLByAppendingPathComponent:@"Frameworks/KosmicKrisp.framework/KosmicKrisp"];
            if (RegularReadableFile(driverURL)) return driverURL.path;
            if (failure) *failure = @"应用未打包可读的 KosmicKrisp.framework。";
            return nil;
        }
    }
    if (failure) *failure = @"没有可用的 Metal 4 设备。";
    return nil;
}
#endif

static NSString *IDroidmonyPreparedDataDiskGUID(NSURL *dataDiskURL) {
    if (!dataDiskURL.isFileURL || !dataDiskURL.path.isAbsolutePath) return nil;
    const int descriptor = open(dataDiskURL.fileSystemRepresentation,
                                O_RDONLY | O_CLOEXEC);
    if (descriptor < 0) return nil;
    uint8_t raw[16] = {};
    const ssize_t count = pread(descriptor, raw, sizeof(raw), 512 + 56);
    close(descriptor);
    if (count != (ssize_t)sizeof(raw)) return nil;
    static const char alphabet[] = "0123456789abcdef";
    char encoded[33] = {};
    unsigned nonzero = 0;
    for (size_t index = 0; index < sizeof(raw); ++index) {
        nonzero |= raw[index];
        encoded[index * 2] = alphabet[raw[index] >> 4];
        encoded[index * 2 + 1] = alphabet[raw[index] & 15];
    }
    return nonzero ? [NSString stringWithUTF8String:encoded] : nil;
}

static NSString *IDroidmonyPreparedDataDiskReceiptPath(void) {
    NSArray<NSString *> *directories =
        NSSearchPathForDirectoriesInDomains(NSLibraryDirectory, NSUserDomainMask, YES);
    NSString *library = directories.firstObject;
    return library.length ? [library stringByAppendingPathComponent:
        @"Kernarium-Linux-Prepared.plist"] : nil;
}

static NSDictionary *IDroidmonyReadPreparedDataDiskReceipts(void) {
    NSString *path = IDroidmonyPreparedDataDiskReceiptPath();
    if (!path.length) return @{};
    NSError *problem = nil;
    NSDictionary *attributes =
        [NSFileManager.defaultManager attributesOfItemAtPath:path error:&problem];
    if (![attributes[NSFileType] isEqual:NSFileTypeRegular] ||
        [attributes[NSFileSize] unsignedLongLongValue] == 0 ||
        [attributes[NSFileSize] unsignedLongLongValue] > (1ULL << 20)) return @{};
    NSData *data = [NSData dataWithContentsOfFile:path options:0 error:&problem];
    if (!data) return @{};
    id plist = [NSPropertyListSerialization propertyListWithData:data
        options:NSPropertyListImmutable format:nil error:&problem];
    return [plist isKindOfClass:NSDictionary.class] ? plist : @{};
}

static BOOL IDroidmonyWritePreparedDataDiskReceipts(NSDictionary *receipts) {
    NSString *path = IDroidmonyPreparedDataDiskReceiptPath();
    if (!path.length || ![receipts isKindOfClass:NSDictionary.class]) return NO;
    NSError *problem = nil;
    NSData *encoded = [NSPropertyListSerialization dataWithPropertyList:receipts
        format:NSPropertyListXMLFormat_v1_0 options:0 error:&problem];
    if (!encoded || ![encoded writeToFile:path options:NSDataWritingAtomic error:&problem])
        return NO;
    [NSFileManager.defaultManager setAttributes:@{NSFilePosixPermissions: @(0600)}
                                       ofItemAtPath:path error:nil];
    return YES;
}

static void IDroidmonyForgetPreparedDataDisk(NSURL *dataDiskURL) {
    NSString *guid = IDroidmonyPreparedDataDiskGUID(dataDiskURL);
    if (!guid) return;
    NSDictionary *receipts = IDroidmonyReadPreparedDataDiskReceipts();
    if (!receipts[guid]) return;
    NSMutableDictionary *remaining = [receipts mutableCopy];
    [remaining removeObjectForKey:guid];
    (void)IDroidmonyWritePreparedDataDiskReceipts(remaining.copy);
}

static BOOL CreateSparseDataDiskIfMissing(NSURL *url, uint32_t gib,
                                          NSError **error) {
    if (!url.isFileURL || !url.path.isAbsolutePath || gib < 16 || gib > 2048) {
        if (error) *error = IDroidmonyError(EINVAL, @"iDroidmony 数据盘路径或容量无效。");
        return NO;
    }
    struct stat attributes = {};
    if (lstat(url.fileSystemRepresentation, &attributes) == 0) {
        if (!S_ISREG(attributes.st_mode) ||
            attributes.st_size != (off_t)((uint64_t)gib << 30)) {
            if (error) *error = IDroidmonyError(EINVAL,
                @"iDroidmony 数据盘必须是大小与清单一致的普通稀疏文件。");
            return NO;
        }
        return access(url.fileSystemRepresentation, R_OK | W_OK) == 0;
    }
    if (errno != ENOENT) {
        if (error) *error = IDroidmonyError(errno, @"无法检查 iDroidmony 数据盘。");
        return NO;
    }
    const int descriptor = open(url.fileSystemRepresentation,
                                O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0644);
    if (descriptor < 0) {
        if (error) *error = IDroidmonyError(errno, @"无法创建 iDroidmony 稀疏数据盘。");
        return NO;
    }
    const uint64_t bytes = (uint64_t)gib << 30;
    const BOOL ok = ftruncate(descriptor, (off_t)bytes) == 0 &&
                    fsync(descriptor) == 0 && close(descriptor) == 0;
    if (!ok) {
        const int code = errno;
        if (descriptor >= 0) close(descriptor);
        unlink(url.fileSystemRepresentation);
        if (error) *error = IDroidmonyError(code, @"无法初始化 iDroidmony 稀疏数据盘。");
        return NO;
    }
    return YES;
}

static NSString *ConsoleLogPath(void) {
    NSString *documents = NSSearchPathForDirectoriesInDomains(
        NSDocumentDirectory, NSUserDomainMask, YES).firstObject;
    return documents.length
        ? [documents stringByAppendingPathComponent:@"Firmware-linux-console.log"] : nil;
}

static NSString *ReadLinuxConsoleStopReason(int descriptor, const struct stat &start) {
    struct stat end = {};
    if (descriptor < 0 || !S_ISREG(start.st_mode) || fstat(descriptor, &end) != 0 ||
        end.st_size <= start.st_size) return nil;
    char tail[32 * 1024 + 1];
    const off_t offset = MAX(start.st_size, end.st_size - (off_t)sizeof(tail) + 1);
    const off_t readStart = offset > start.st_size ? offset - 1 : offset;
    const size_t size = (size_t)(end.st_size - readStart);
    if (pread(descriptor, tail, size, readStart) != (ssize_t)size) return nil;
    size_t skip = 0;
    if (readStart < start.st_size) {
        while (skip < size && tail[skip++] != '\n') { }
    }
    NSString *console = [[NSString alloc] initWithBytes:tail + skip length:size - skip
        encoding:NSISOLatin1StringEncoding];
    return ONFLinuxConsoleStopReason(console);
}

constexpr uint32_t ProvisioningVersion = 1;
constexpr size_t ProvisioningHeaderSize = 96;
constexpr size_t ProvisioningCompletionSize = 16;
constexpr size_t ProvisioningReadySize = 16;
constexpr size_t ProvisioningDigestSize = 48;

struct PinnedAppleInput {
    const char *component;
    const char *file;
    uint64_t bytes;
    const char *manifestSHA384;
    bool aea;
};

constexpr PinnedAppleInput PinnedAppleInputs[] = {
    {"DeviceTree", "DeviceTree.n841ap.im4p", 37026ULL,
     "2822c463c4e98fb2f9a74b25faf699cfc9ad7299e50977e3f60301c16903e13a62f802e722ba54a3d5867ff975dd65e4",
     false},
    {"Cryptex1,SystemOS", "094-32062-048.dmg.aea", 1677721600ULL,
     "f88a1e6d804e9436c8a1bb428b530bd89005db7795f3b2103fb8c80eb71f68ab6d6c27ba94985fa1e95c0ce3b1a71cbb",
     true},
    {"OS", "094-31934-048.dmg.aea", 6576668672ULL,
     "29a745ad915645f616561d617d16b48116a8ba4fab38012a70633a577eac6a8522e4babe7b5bd4f1d1a31798eae9eb39",
     true},
};
static_assert(sizeof(PinnedAppleInputs) / sizeof(PinnedAppleInputs[0]) == 3);

static uint64_t PinnedAppleInputTotalBytes() {
    uint64_t total = 0;
    for (const auto &input : PinnedAppleInputs) total += input.bytes;
    return total;
}

static void PutLE32(uint8_t *bytes, uint32_t value) {
    for (unsigned index = 0; index < 4; ++index)
        bytes[index] = (uint8_t)(value >> (index * 8));
}

static void PutLE64(uint8_t *bytes, uint64_t value) {
    for (unsigned index = 0; index < 8; ++index)
        bytes[index] = (uint8_t)(value >> (index * 8));
}

static uint32_t GetLE32(const uint8_t *bytes) {
    uint32_t value = 0;
    for (unsigned index = 0; index < 4; ++index)
        value |= (uint32_t)bytes[index] << (index * 8);
    return value;
}

static BOOL DecodeHexDigest(NSString *hex, uint8_t digest[ProvisioningDigestSize]) {
    if (![hex isKindOfClass:NSString.class] ||
        hex.length != ProvisioningDigestSize * 2) return NO;
    const char *bytes = hex.UTF8String;
    if (!bytes) return NO;
    for (size_t index = 0; index < ProvisioningDigestSize; ++index) {
        unsigned value = 0;
        for (size_t nibble = 0; nibble < 2; ++nibble) {
            const char character = bytes[index * 2 + nibble];
            unsigned digit = 0;
            if (character >= '0' && character <= '9') digit = (unsigned)(character - '0');
            else if (character >= 'a' && character <= 'f')
                digit = (unsigned)(character - 'a' + 10);
            else return NO;
            value = (value << 4) | digit;
        }
        digest[index] = (uint8_t)value;
    }
    return YES;
}

static BOOL SetSocketNonBlocking(int descriptor) {
    const int flags = fcntl(descriptor, F_GETFL, 0);
    return flags >= 0 && fcntl(descriptor, F_SETFL, flags | O_NONBLOCK) == 0;
}

static BOOL WaitForSocket(int descriptor, short events, BOOL (^canceled)(void)) {
    for (;;) {
        if (canceled()) {
            errno = ECANCELED;
            return NO;
        }
        struct pollfd entry = {.fd = descriptor, .events = events, .revents = 0};
        const int result = poll(&entry, 1, 250);
        if (result > 0) {
            if (entry.revents & events) return YES;
            errno = ECONNRESET;
            return NO;
        }
        if (result == 0) continue;
        if (errno != EINTR) return NO;
    }
}

static BOOL WriteAllWithCancellation(int descriptor, const void *bytes,
                                     size_t length, BOOL (^canceled)(void),
                                     NSError **error) {
    const uint8_t *cursor = (const uint8_t *)bytes;
    while (length) {
        if (canceled()) {
            if (error) *error = IDroidmonyError(ECANCELED, @"Apple 输入传输已停止。");
            return NO;
        }
        const ssize_t count = send(descriptor, cursor, length, 0);
        if (count > 0) {
            cursor += (size_t)count;
            length -= (size_t)count;
            continue;
        }
        if (count < 0 && errno == EINTR) continue;
        if (count < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            if (!WaitForSocket(descriptor, POLLOUT, canceled)) {
                if (error) *error = IDroidmonyError(errno ?: EIO,
                    [NSString stringWithFormat:@"Apple 输入写入失败：%s。", strerror(errno)]);
                return NO;
            }
            continue;
        }
        if (error) *error = IDroidmonyError(errno ?: EIO,
            [NSString stringWithFormat:@"Apple 输入写入失败：%s。", strerror(errno)]);
        return NO;
    }
    return YES;
}

static BOOL ReadExactWithCancellation(int descriptor, void *bytes, size_t length,
                                      BOOL (^canceled)(void), NSError **error) {
    uint8_t *cursor = (uint8_t *)bytes;
    while (length) {
        if (canceled()) {
            if (error) *error = IDroidmonyError(ECANCELED, @"等待客体准备结果已停止。");
            return NO;
        }
        const ssize_t count = recv(descriptor, cursor, length, 0);
        if (count > 0) {
            cursor += (size_t)count;
            length -= (size_t)count;
            continue;
        }
        if (count == 0) {
            if (error) *error = IDroidmonyError(ECONNRESET,
                @"客体在返回最终状态前关闭了 provisioning console。");
            return NO;
        }
        if (errno == EINTR) continue;
        if (errno == EAGAIN || errno == EWOULDBLOCK) {
            if (!WaitForSocket(descriptor, POLLIN, canceled)) {
                if (error) *error = IDroidmonyError(errno ?: EIO,
                    [NSString stringWithFormat:@"读取客体准备结果失败：%s。", strerror(errno)]);
                return NO;
            }
            continue;
        }
        if (error) *error = IDroidmonyError(errno ?: EIO,
            [NSString stringWithFormat:@"读取客体准备结果失败：%s。", strerror(errno)]);
        return NO;
    }
    return YES;
}

static BOOL ReadProvisioningReady(int descriptor, BOOL (^canceled)(void),
                                  uint32_t *state, NSError **error) {
    uint8_t ready[ProvisioningReadySize] = {};
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(30);
    uint8_t *cursor = ready;
    size_t remaining = sizeof(ready);
    while (remaining) {
        if (canceled()) {
            errno = ECANCELED;
            if (error) *error = IDroidmonyError(ECANCELED, @"等待客体上传就绪已停止。");
            return NO;
        }
        const ssize_t count = recv(descriptor, cursor, remaining, 0);
        if (count > 0) {
            cursor += (size_t)count;
            remaining -= (size_t)count;
            continue;
        }
        if (count == 0) {
            if (error) *error = IDroidmonyError(ECONNRESET,
                @"客体未返回上传就绪帧；宿主与 Linux 客体版本不兼容，未发送固件。");
            return NO;
        }
        if (errno == EINTR) continue;
        if (errno != EAGAIN && errno != EWOULDBLOCK) {
            if (error) *error = IDroidmonyError(errno,
                [NSString stringWithFormat:@"读取客体上传就绪帧失败：%s。", strerror(errno)]);
            return NO;
        }
        const auto now = std::chrono::steady_clock::now();
        if (now >= deadline) {
            errno = ETIMEDOUT;
            if (error) *error = IDroidmonyError(ETIMEDOUT,
                @"等待客体上传就绪帧超时；宿主与 Linux 客体版本不兼容，未发送固件。");
            return NO;
        }
        const auto left = std::chrono::duration_cast<std::chrono::milliseconds>(deadline - now);
        struct pollfd entry = {.fd = descriptor, .events = POLLIN, .revents = 0};
        const int timeout = (int)MIN((int64_t)250, MAX((int64_t)1, left.count()));
        const int polled = poll(&entry, 1, timeout);
        if (polled < 0 && errno != EINTR) {
            if (error) *error = IDroidmonyError(errno,
                [NSString stringWithFormat:@"等待客体上传就绪帧失败：%s。", strerror(errno)]);
            return NO;
        }
        if (polled > 0 && !(entry.revents & POLLIN)) {
            if (error) *error = IDroidmonyError(ECONNRESET,
                @"客体在上传就绪前关闭了 provisioning console。");
            return NO;
        }
    }
    if (memcmp(ready, "KFREADY1", 8) != 0 || GetLE32(ready + 8) > 2 ||
        GetLE32(ready + 12) != 0) {
        if (error) *error = IDroidmonyError(EPROTO,
            @"客体上传就绪帧无效；未发送固件。");
        return NO;
    }
    if (state) *state = GetLE32(ready + 8);
    return YES;
}

static BOOL AcknowledgeProvisioningReady(int descriptor, uint32_t state,
                                         BOOL (^canceled)(void), NSError **error) {
    uint8_t acknowledgement[ProvisioningReadySize] = {};
    memcpy(acknowledgement, "KFACT001", 8);
    PutLE32(acknowledgement + 8, state);
    return WriteAllWithCancellation(descriptor, acknowledgement, sizeof(acknowledgement),
                                    canceled, error);
}

static NSString *ProvisioningStatusDescription(uint32_t status) {
    switch (status) {
    case 0: return @"准备完成";
    case 1: return @"请求头无效";
    case 2: return @"Apple 输入顺序不匹配";
    case 3: return @"Apple 输入文件名不匹配";
    case 4: return @"Apple 输入大小不匹配";
    case 5: return @"请求中的传输摘要与组件摘要策略不符";
    case 6: return @"客体 SHA-384 校验失败";
    case 7: return @"客体写入固件临时文件或离线 FCS 密钥缓存失败";
    case 8: return @"virtio-console 传输错误";
    case 9: return @"客体无法启动 fwprep";
    case 10: return @"fwprep 安装失败";
    case 11: return @"客体清理临时输入失败";
    case 12: return @"客体写入 prepared 标记失败";
    case 13: return @"客体 prepared 状态校验失败";
    default: return @"未知客体错误";
    }
}

static int ConnectUnixSocket(NSString *name, BOOL (^canceled)(void),
                             NSTimeInterval patience) {
    const auto deadline = std::chrono::steady_clock::now() +
        std::chrono::milliseconds((long long)(patience * 1000));
    for (;;) {
        if (canceled()) return -1;
        const int descriptor = socket(AF_UNIX, SOCK_STREAM, 0);
        if (descriptor < 0) return -1;
        if (fcntl(descriptor, F_SETFD, FD_CLOEXEC) != 0) {
            const int code = errno;
            close(descriptor);
            errno = code;
            return -1;
        }
        struct sockaddr_un address = {};
        address.sun_family = AF_UNIX;
        const char *path = name.fileSystemRepresentation;
        if (!path || strlen(path) >= sizeof(address.sun_path)) {
            close(descriptor);
            errno = ENAMETOOLONG;
            return -1;
        }
        memcpy(address.sun_path, path, strlen(path) + 1);
        const socklen_t length = (socklen_t)(offsetof(struct sockaddr_un, sun_path) +
                                             strlen(address.sun_path) + 1);
        if (connect(descriptor, (struct sockaddr *)&address, length) == 0) {
#ifdef SO_NOSIGPIPE
            int noSignal = 1;
            (void)setsockopt(descriptor, SOL_SOCKET, SO_NOSIGPIPE,
                             &noSignal, sizeof(noSignal));
#endif
            return descriptor;
        }
        const int code = errno;
        close(descriptor);
        if (std::chrono::steady_clock::now() >= deadline) {
            errno = code;
            return -1;
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
    }
}

static BOOL IDroidmonyWriteBatteryReport(int descriptor,
                                         const ONFHostBatteryReport &report) {
    uint8_t record[ONFHostBatteryWireRecordSize];
    ONFHostBatteryReportEncode(record, &report);
    size_t sent = 0;
    while (sent < sizeof(record)) {
        const ssize_t count = send(descriptor, record + sent, sizeof(record) - sent, 0);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) return NO;
        sent += (size_t)count;
    }
    return YES;
}

static ONFHostBatteryReport IDroidmonyHostBatteryReport(void) {
    UIDevice *device = UIDevice.currentDevice;
    const BOOL wasEnabled = device.batteryMonitoringEnabled;
    if (!wasEnabled) device.batteryMonitoringEnabled = YES;
    const NSInteger percent = ONFHostBatteryPercent(device.batteryLevel);
    const UIDeviceBatteryState state = ONFHostBatteryState(device.batteryState);
    if (!wasEnabled) device.batteryMonitoringEnabled = NO;

    ONFHostBatteryReport report = {};
    report.percent = percent == NSNotFound ? 0 : (int32_t)percent;
    report.status = state == UIDeviceBatteryStateCharging ? ONFHostBatteryStatusCharging
        : state == UIDeviceBatteryStateFull ? ONFHostBatteryStatusFull
        : state == UIDeviceBatteryStateUnplugged ? ONFHostBatteryStatusDischarging
        : ONFHostBatteryStatusUnknown;
    report.plugged = state == UIDeviceBatteryStateCharging ||
                     state == UIDeviceBatteryStateFull ? 1 : 0;
    report.present = percent == NSNotFound ? ONFHostBatteryNotPresent : ONFHostBatteryPresent;
    /* UIKit exposes no temperature; 25.0°C is an explicit neutral estimate. */
    report.temperature = 250;
    report.voltage = 0;
    report.current = 0;
    report.charge = ONFHostBatteryUnknownValue;
    report.cycles = ONFHostBatteryUnknownValue;
    return report;
}

static void IDroidmonyBatteryLoop(NSString *port, BOOL (^canceled)(void)) {
    @autoreleasepool {
        NSThread.currentThread.name = @"idroidmony-host-battery";
        const auto reconnectDelay = std::chrono::milliseconds(250);
        const auto sampleInterval = std::chrono::seconds(15);
        while (!canceled()) {
            const int descriptor = ConnectUnixSocket(port, canceled, 0.0);
            if (descriptor < 0) {
                if (canceled()) break;
                IDroidmonyLog("host battery virtio-console connect failed errno=%d", errno);
                std::this_thread::sleep_for(reconnectDelay);
                continue;
            }
            IDroidmonyLog("host battery link connected; publishing initial IDBT report");
            while (!canceled()) {
                const ONFHostBatteryReport report = IDroidmonyHostBatteryReport();
                if (!IDroidmonyWriteBatteryReport(descriptor, report)) break;
                if (report.present) {
                    IDroidmonyLog("host battery IDBT report sent percent=%d status=%d plugged=%d",
                                  report.percent, report.status, report.plugged);
                } else {
                    IDroidmonyLog("host battery IDBT report sent with unavailable host battery");
                }
                for (auto elapsed = std::chrono::milliseconds(0);
                     elapsed < sampleInterval && !canceled();
                     elapsed += std::chrono::milliseconds(250))
                    std::this_thread::sleep_for(std::chrono::milliseconds(250));
            }
            close(descriptor);
            if (!canceled()) IDroidmonyLog("host battery virtio-console disconnected; reconnecting");
        }
    }
}

}  // namespace

@interface ONFIDroidmonyRuntime : NSObject <ONFGuestRuntimeBackend>
- (instancetype)initWithRootfs:(NSURL *)rootfs
                         kernel:(NSURL *)kernel
                         initrd:(NSURL *)initrd
                       dataDisk:(NSURL *)dataDisk
                         dataGiB:(uint32_t)dataGiB
                     appleInputs:(NSArray<NSDictionary *> *)appleInputs
            provisioningObserver:(id<ONFKernariumLinuxProvisioningObserver>)observer
                           size:(CGSize)size
                            dpi:(uint32_t)dpi
                         memory:(uint32_t)memoryMiB
                     processors:(uint32_t)processors
                 hostVulkanEnabled:(BOOL)hostVulkanEnabled
      guestGPUPayloadVerified:(BOOL)guestGPUPayloadVerified;
@end

static ONFIDroidmonyRuntime *ActiveIDroidmonyRuntime;
static BOOL IDroidmonyRequiresReopen;

@implementation ONFIDroidmonyRuntime {
    UIView *_display;
    NSURL *_rootfs;
    NSURL *_kernel;
    NSURL *_initrd;
    NSURL *_dataDisk;
    uint32_t _dataGiB;
    NSArray<NSDictionary *> *_appleInputs;
    __weak id<ONFKernariumLinuxProvisioningObserver> _provisioningObserver;
    CGSize _displaySize;
    uint32_t _dpi;
    uint32_t _memoryMiB;
    uint32_t _processors;
    BOOL _hostVulkanEnabled;
    BOOL _guestGPUPayloadVerified;
    dispatch_queue_t _controls;
    ONFGuestRuntimeState _state;
    NSUInteger _contacts;
    BOOL _started;
    BOOL _ready;
    BOOL _pauseRequested;
    BOOL _workerRequiresReopen;
    std::atomic_bool _retryAfterMappingFailure;
    std::atomic<IDroidmonyVulkanStatus> _hostVulkanStatus;
    std::atomic_bool _jitReady;
    std::atomic_bool _runReturned;
    std::atomic_bool _panelConnectorStop;
    std::atomic_bool _panelConnected;
    std::atomic_bool _panelFrameReceived;
    std::atomic_bool _provisioningStop;
    std::atomic_bool _batteryStop;
    std::mutex _engineMutex;
    std::unique_ptr<IDroidmonyEngine> _engine;
    std::atomic_bool _stopRequested;
    std::atomic_bool _runEntered;
    void *_ram;
    void *_jitRX;
    void *_jitRW;
    std::atomic<size_t> _jitBytes;
    NSString *_runDirectory;
    NSURL *_serialURL;
    IKernelPanelBridge *_panelBridge;
    UIView *_panelView;
}

@synthesize stateChanged = _stateChanged, stopped = _stopped;

- (instancetype)initWithRootfs:(NSURL *)rootfs
                         kernel:(NSURL *)kernel
                         initrd:(NSURL *)initrd
                       dataDisk:(NSURL *)dataDisk
                         dataGiB:(uint32_t)dataGiB
                     appleInputs:(NSArray<NSDictionary *> *)appleInputs
            provisioningObserver:(id<ONFKernariumLinuxProvisioningObserver>)observer
                           size:(CGSize)size
                            dpi:(uint32_t)dpi
                         memory:(uint32_t)memoryMiB
                     processors:(uint32_t)processors
                 hostVulkanEnabled:(BOOL)hostVulkanEnabled
      guestGPUPayloadVerified:(BOOL)guestGPUPayloadVerified {
    if ((self = [super init])) {
        _display = [[UIView alloc] initWithFrame:CGRectZero];
        _display.backgroundColor = UIColor.blackColor;
        _display.userInteractionEnabled = NO;
        _rootfs = rootfs;
        _kernel = kernel;
        _initrd = initrd;
        _dataDisk = dataDisk;
        _dataGiB = dataGiB;
        _appleInputs = [appleInputs copy];
        _provisioningObserver = observer;
        _displaySize = size;
        _dpi = dpi;
        _memoryMiB = memoryMiB;
        _processors = processors;
        _guestGPUPayloadVerified = guestGPUPayloadVerified;
        _hostVulkanEnabled = hostVulkanEnabled && guestGPUPayloadVerified;
        _hostVulkanStatus.store(_hostVulkanEnabled ? IDroidmonyVulkanStatus::Waiting
                                                   : IDroidmonyVulkanStatus::Disabled);
        _state = ONFGuestRuntimeStateCreated;
        _stopRequested.store(false);
        _runEntered.store(false);
        _retryAfterMappingFailure.store(false);
        _jitBytes.store(0);
        _jitReady.store(false);
        _runReturned.store(false);
        _panelConnectorStop.store(false);
        _panelConnected.store(false);
        _panelFrameReceived.store(false);
        _provisioningStop.store(false);
        _batteryStop.store(false);
        _controls = dispatch_queue_create("org.oldnewios.idroidmony.control",
                                          DISPATCH_QUEUE_SERIAL);
    }
    return self;
}

- (NSInteger)maximumContacts { return 10; }
- (UIView *)nativeDisplayView { return _display; }
- (CGSize)nativeGuestDisplaySize { return _displaySize; }
- (BOOL)live {
    return ActiveIDroidmonyRuntime == self && !_runReturned.load();
}
- (BOOL)isExecutionPrepared { return _jitReady.load() && [self live]; }
- (BOOL)isReady {
    return _panelConnected.load() && _panelFrameReceived.load() &&
           !_pauseRequested && !_stopRequested.load() && [self live];
}
- (BOOL)isRunning {
    return _state == ONFGuestRuntimeStateRunning && [self live];
}
- (BOOL)hasReceivedDisplayFrame { return _panelFrameReceived.load(); }
- (uint64_t)jitCodeCacheBytes { return _jitBytes.load(); }
- (BOOL)canRetryLaunchInProcess {
    return _runReturned.load() && _retryAfterMappingFailure.load() && !IDroidmonyRequiresReopen;
}
- (NSString *)hostVulkanStatus {
    if (!_guestGPUPayloadVerified)
        return @"未随 guest package 提供已验证 GPU payload；本次不会把 KosmicKrisp 传给 Venus，继续 CPU 路径。";
    switch (_hostVulkanStatus.load()) {
        case IDroidmonyVulkanStatus::Waiting:
            return @"等待宿主 Vulkan 驱动和 Metal 共享内存探测。";
        case IDroidmonyVulkanStatus::DriverUnavailable:
            return @"KosmicKrisp 或 Metal 4 不可用，继续走 CPU 路径。";
        case IDroidmonyVulkanStatus::ApertureRejected:
            return @"宿主 Metal 共享内存测试未通过，继续走 CPU 路径。";
        case IDroidmonyVulkanStatus::DriverPassedToEngine:
            return @"已向引擎传入 KosmicKrisp；尚未确认 Linux Venus 设备或 iOS 桌面 GPU 加速。";
        case IDroidmonyVulkanStatus::Disabled:
            return @"Venus 未开启，本轮使用 CPU 路径。";
    }
    return @"Venus 状态未知。";
}

- (void)publish:(ONFGuestRuntimeState)state {
    if (_state == state) return;
    _state = state;
    IDroidmonyLog("state=%ld", (long)state);
    if (self.stateChanged) self.stateChanged(state);
}

- (void)reportProvisioningPhase:(ONFKernariumLinuxProvisioningPhase)phase
                        message:(NSString *)message
                           done:(uint64_t)done
                          total:(uint64_t)total {
    dispatch_async(dispatch_get_main_queue(), ^{
        id<ONFKernariumLinuxProvisioningObserver> observer = self->_provisioningObserver;
        if (!observer) return;
        [observer kernariumLinuxProvisioningPhase:phase message:message
                                             done:done total:total];
    });
}

- (void)finish:(NSError *)error {
    IDroidmonyLog("finish previous-state=%ld error-code=%ld message=%s",
                  (long)_state, (long)error.code,
                  error.localizedDescription.UTF8String ?: "none");
    _ready = NO;
    _jitReady.store(false);
    _panelConnectorStop.store(true);
    _provisioningStop.store(true);
    _batteryStop.store(true);
    _panelConnected.store(false);
    _panelFrameReceived.store(false);
    _contacts = 0;
    IKernelPanelBridge *panel = nil;
    {
        std::lock_guard<std::mutex> hold(_engineMutex);
        panel = _panelBridge;
        _panelBridge = nil;
    }
    [panel stop];
    dispatch_async(dispatch_get_main_queue(), ^{
        [self->_panelView removeFromSuperview];
        self->_panelView = nil;
    });
    if (ActiveIDroidmonyRuntime == self) ActiveIDroidmonyRuntime = nil;
    NSNumber *rawExit = error.userInfo[ONFIDroidmonyRawExitStatusKey];
    const BOOL engineStoppedNormally = !error ||
        (rawExit && rawExit.intValue <= 1 && rawExit.intValue >= 0 &&
         !error.userInfo[ONFIDroidmonyGuestStopReasonKey]);
    [self publish:engineStoppedNormally ? ONFGuestRuntimeStateExited : ONFGuestRuntimeStateFailed];
    if (self.stopped) self.stopped(error);
}

- (void)nativeDisplayViewDidLayout:(UIView *)view {
    if (_state != ONFGuestRuntimeStateCreated || view != _display || !view.window ||
        CGRectIsEmpty(view.bounds)) return;
    if (IDroidmonyRequiresReopen) {
        [self finish:IDroidmonyError(3, @"上次 iDroidmony 运行退出未确认；请重开宿主后再运行。")];
        return;
    }
    if (ActiveIDroidmonyRuntime) {
        [self finish:IDroidmonyError(4, @"当前宿主进程已有 iDroidmony 会话。")];
        return;
    }
    if (_started) return;
    _started = YES;
    ActiveIDroidmonyRuntime = self;
    [self publish:ONFGuestRuntimeStateLoaded];
    [NSThread detachNewThreadWithBlock:^{ @autoreleasepool {
        NSThread.currentThread.name = @"idroidmony-runtime";
        NSError *error = [self runOnWorker];
        _runReturned.store(true);
        dispatch_async(_controls, ^{
            dispatch_async(dispatch_get_main_queue(), ^{
                if (self->_workerRequiresReopen) IDroidmonyRequiresReopen = YES;
                [self finish:error];
            });
        });
    }}];
}

- (int)connectConsoleNamed:(NSString *)name {
    return ConnectUnixSocket(name, ^BOOL {
        return self->_panelConnectorStop.load() || self->_runReturned.load();
    }, 120.0);
}

- (void)connectPanelLoop {
    @autoreleasepool {
        NSThread.currentThread.name = @"idroidmony-panel-console";
        int descriptor = -1;
        while (!_panelConnectorStop.load() && !_runReturned.load()) {
            descriptor = [self connectConsoleNamed:@"ctl"];
            if (descriptor >= 0) break;
            std::this_thread::sleep_for(std::chrono::milliseconds(75));
        }
        if (descriptor < 0) return;
        __block BOOL accepted = NO;
        __block NSError *bridgeError = nil;
        dispatch_sync(dispatch_get_main_queue(), ^{
            if (self->_panelConnectorStop.load() || self->_runReturned.load()) return;
            IKernelPanelBridge *bridge =
                [[IKernelPanelBridge alloc] initWithConnectedSocket:descriptor
                                                              error:&bridgeError];
            if (!bridge) return;
            accepted = YES;
            {
                std::lock_guard<std::mutex> hold(self->_engineMutex);
                self->_panelBridge = bridge;
            }
            self->_panelView = bridge.displayView;
            self->_panelView.translatesAutoresizingMaskIntoConstraints = NO;
            self->_panelView.userInteractionEnabled = NO;
            [self->_display addSubview:self->_panelView];
            [NSLayoutConstraint activateConstraints:@[
                [self->_panelView.leadingAnchor constraintEqualToAnchor:self->_display.leadingAnchor],
                [self->_panelView.trailingAnchor constraintEqualToAnchor:self->_display.trailingAnchor],
                [self->_panelView.topAnchor constraintEqualToAnchor:self->_display.topAnchor],
                [self->_panelView.bottomAnchor constraintEqualToAnchor:self->_display.bottomAnchor],
            ]];
            __weak typeof(self) weakSelf = self;
            bridge.connectionChanged = ^(BOOL connected, NSError *error) {
                ONFIDroidmonyRuntime *strongSelf = weakSelf;
                if (!strongSelf) return;
                strongSelf->_panelConnected.store(connected);
                if (!connected) {
                    IDroidmonyLog("panel disconnected error=%s",
                                  error.localizedDescription.UTF8String ?: "none");
                }
            };
            bridge.frameReceived = ^(uint32_t width, uint32_t height, uint32_t sequence) {
                (void)width; (void)height; (void)sequence;
                ONFIDroidmonyRuntime *strongSelf = weakSelf;
                if (!strongSelf) return;
                strongSelf->_panelFrameReceived.store(true);
                if (!strongSelf->_pauseRequested && !strongSelf->_stopRequested.load())
                    [strongSelf publish:ONFGuestRuntimeStateRunning];
            };
            [bridge start];
            self->_panelConnected.store(YES);
        });
        if (!accepted) {
            close(descriptor);
            IDroidmonyLog("panel bridge setup failed error=%s",
                          bridgeError.localizedDescription.UTF8String ?: "unknown");
        }
    }
}

- (void)provisioningLoop {
    @autoreleasepool {
        NSThread.currentThread.name = @"idroidmony-provisioning-console";
        const uint64_t total = PinnedAppleInputTotalBytes();
        NSArray<NSDictionary *> *appleInputs = _appleInputs;
        BOOL (^consoleCanceled)(void) = ^BOOL {
            return self->_panelConnectorStop.load() || self->_runReturned.load() ||
                   self->_provisioningStop.load();
        };
        uint32_t guestState = UINT32_MAX;
        BOOL guestReadyAcknowledged = NO;
        int descriptor = -1;
        if (appleInputs.count != 3) {
            [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseWaitingForGuest
                message:@"宿主记录了 prepared 状态；正在确认客体是否需要缓存修复或直接启动面板…"
                done:0 total:total];
            while (!consoleCanceled()) {
                descriptor = ConnectUnixSocket(@"snd", consoleCanceled, 0.0);
                if (descriptor >= 0) {
                    NSError *readyError = nil;
                    if (!ReadProvisioningReady(descriptor, consoleCanceled,
                                               &guestState, &readyError)) {
                        close(descriptor);
                        [self reportProvisioningPhase:
                            ONFKernariumLinuxProvisioningPhaseFailed
                            message:readyError.localizedDescription ?: @"客体上传就绪帧无效。"
                            done:0 total:total];
                        return;
                    }
                    if (guestState == 2) {
                        if (!AcknowledgeProvisioningReady(descriptor, guestState,
                                                          consoleCanceled, &readyError)) {
                            close(descriptor);
                            [self reportProvisioningPhase:
                                ONFKernariumLinuxProvisioningPhaseFailed
                                message:readyError.localizedDescription ?:
                                    @"无法确认客体已准备完成。"
                                done:total total:total];
                            return;
                        }
                        close(descriptor);
                        if (!ONFKernariumLinuxDataDiskMarkPrepared(_dataDisk, _dataGiB))
                            IDroidmonyLog("prepared receipt persist failed after guest handshake");
                        [self reportProvisioningPhase:
                            ONFKernariumLinuxProvisioningPhaseAlreadyPrepared
                            message:@"Linux 客体已确认数据盘完成准备，未重新传输输入。"
                            done:total total:total];
                        return;
                    }
                    if (guestState > 1) {
                        close(descriptor);
                        [self reportProvisioningPhase:
                            ONFKernariumLinuxProvisioningPhaseFailed
                            message:@"Linux 客体报告了未知的准备状态；未发送固件。"
                            done:0 total:total];
                        return;
                    }
                    IDroidmonyForgetPreparedDataDisk(_dataDisk);
                    [self reportProvisioningPhase:guestState == 1
                            ? ONFKernariumLinuxProvisioningPhaseNeedsCacheRepairInputs
                            : ONFKernariumLinuxProvisioningPhaseVerifying
                        message:guestState == 1
                            ? @"客体请求恢复已准备系统缓存；正在复用本地 Apple 输入…"
                            : @"客体需要准备 Apple 输入；正在复用或获取本地组件…"
                        done:0 total:total];
                    __block NSArray<NSDictionary *> *repairInputs = nil;
                    __block NSError *repairError = nil;
                    const auto completionClaim =
                        std::make_shared<std::atomic<bool>>(false);
                    dispatch_semaphore_t replySignal = dispatch_semaphore_create(0);
                    dispatch_sync(dispatch_get_main_queue(), ^{
                        id<ONFKernariumLinuxProvisioningObserver> observer =
                            self->_provisioningObserver;
                        if ([observer respondsToSelector:
                                @selector(kernariumLinuxCacheRepairInputsRequired:)]) {
                            [observer kernariumLinuxCacheRepairInputsRequired:
                                ^(NSArray<NSDictionary *> *inputs, NSError *error) {
                                    bool expected = false;
                                    if (!completionClaim->compare_exchange_strong(
                                            expected, true)) return;
                                    repairInputs = [inputs copy];
                                    repairError = error;
                                    dispatch_semaphore_signal(replySignal);
                                }];
                        } else {
                            repairError = IDroidmonyError(
                                ENOTSUP, @"宿主不支持缓存恢复输入复用。");
                            dispatch_semaphore_signal(replySignal);
                        }
                    });
                    BOOL replyReceived = NO;
                    while (!consoleCanceled()) {
                        const long waitStatus = dispatch_semaphore_wait(
                            replySignal,
                            dispatch_time(DISPATCH_TIME_NOW, 100 * NSEC_PER_MSEC));
                        if (waitStatus == 0) {
                            replyReceived = YES;
                            break;
                        }
                    }
                    if (!replyReceived || repairError || repairInputs.count != 3) {
                        close(descriptor);
                        descriptor = -1;
                        if (!consoleCanceled()) {
                            [self reportProvisioningPhase:
                                ONFKernariumLinuxProvisioningPhaseFailed
                                message:repairError.localizedDescription ?:
                                    @"无法恢复已准备数据盘的 Apple 输入。"
                                done:0 total:total];
                        }
                        return;
                    }
                    appleInputs = repairInputs;
                    if (!AcknowledgeProvisioningReady(descriptor, guestState,
                                                      consoleCanceled, &readyError)) {
                        close(descriptor);
                        [self reportProvisioningPhase:
                            ONFKernariumLinuxProvisioningPhaseFailed
                            message:readyError.localizedDescription ?:
                                @"无法确认客体上传就绪。"
                            done:0 total:total];
                        return;
                    }
                    guestReadyAcknowledged = YES;
                    break;
                }
                if (_panelFrameReceived.load()) {
                    if (!ONFKernariumLinuxDataDiskMarkPrepared(_dataDisk, _dataGiB))
                        IDroidmonyLog("prepared receipt persist failed");
                    [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseAlreadyPrepared
                        message:@"数据盘已处于 prepared 状态，继续启动 ikernel 面板。"
                        done:total total:total];
                    return;
                }
                std::this_thread::sleep_for(std::chrono::milliseconds(75));
            }
            if (descriptor < 0) return;
        }
        [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseVerifying
            message:@"正在复核三个 Apple 输入文件（8.25 GB）…" done:0 total:total];
        NSMutableArray<NSDictionary *> *files = [NSMutableArray arrayWithCapacity:3];
        for (NSUInteger index = 0; index < 3; ++index) {
            const PinnedAppleInput &pinned = PinnedAppleInputs[index];
            NSString *pinnedComponent = [NSString stringWithUTF8String:pinned.component];
            NSString *pinnedFile = [NSString stringWithUTF8String:pinned.file];
            NSString *pinnedManifestDigest =
                [NSString stringWithUTF8String:pinned.manifestSHA384];
            NSDictionary *provided = index < appleInputs.count ? appleInputs[index] : nil;
            NSURL *url = [provided[@"url"] isKindOfClass:NSURL.class] ? provided[@"url"] : nil;
            NSString *component = provided[@"component"];
            NSString *file = provided[@"file"];
            NSString *manifestDigestHex =
                [provided[@"manifestSHA384"] isKindOfClass:NSString.class]
                ? [provided[@"manifestSHA384"] lowercaseString] : nil;
            NSString *transferDigestHex =
                [provided[@"transferSHA384"] isKindOfClass:NSString.class]
                ? [provided[@"transferSHA384"] lowercaseString] : nil;
            NSNumber *bytes = [provided[@"bytes"] isKindOfClass:NSNumber.class]
                ? provided[@"bytes"] : nil;
            uint8_t manifestDigest[ProvisioningDigestSize] = {};
            uint8_t transferDigest[ProvisioningDigestSize] = {};
            struct stat attributes = {};
            if (!url.isFileURL || !url.path.isAbsolutePath ||
                ![component isEqual:pinnedComponent] || ![file isEqual:pinnedFile] ||
                !bytes || bytes.unsignedLongLongValue != pinned.bytes ||
                ![manifestDigestHex isEqual:pinnedManifestDigest] ||
                !DecodeHexDigest(manifestDigestHex, manifestDigest) ||
                !transferDigestHex ||
                !DecodeHexDigest(transferDigestHex, transferDigest) ||
                (pinned.aea ? [transferDigestHex isEqual:manifestDigestHex]
                            : ![transferDigestHex isEqual:manifestDigestHex]) ||
                lstat(url.fileSystemRepresentation, &attributes) != 0 ||
                !S_ISREG(attributes.st_mode) ||
                attributes.st_size != (off_t)pinned.bytes ||
                access(url.fileSystemRepresentation, R_OK) != 0) {
                close(descriptor);
                [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                    message:[NSString stringWithFormat:@"Apple 输入 %@ 与固定 22H401 三项计划不符。",
                             pinnedFile ?: @"(unknown)"]
                    done:0 total:total];
                return;
            }
            [files addObject:@{
                @"url": url,
                @"file": pinnedFile,
                @"bytes": @(pinned.bytes),
                @"manifestSHA384": manifestDigestHex,
                @"transferSHA384": transferDigestHex,
                @"transferDigest": [NSData dataWithBytes:transferDigest
                                                  length:sizeof(transferDigest)],
            }];
        }
        if (descriptor < 0) {
            [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseWaitingForGuest
                message:@"正在等待 Linux 客体连接 provisioning console，或确认其已直接进入面板…"
                done:0 total:total];
            while (!consoleCanceled()) {
                descriptor = ConnectUnixSocket(@"snd", consoleCanceled, 0.0);
                if (descriptor >= 0) break;
                if (_panelFrameReceived.load()) {
                    if (!ONFKernariumLinuxDataDiskMarkPrepared(_dataDisk, _dataGiB))
                        IDroidmonyLog("prepared receipt persist failed");
                    [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseAlreadyPrepared
                        message:@"数据盘已处于 prepared 状态，继续启动 ikernel 面板。"
                        done:total total:total];
                    return;
                }
                std::this_thread::sleep_for(std::chrono::milliseconds(75));
            }
        }
        if (descriptor < 0) return;
        NSError *readyError = nil;
        if (!guestReadyAcknowledged &&
            !ReadProvisioningReady(descriptor, consoleCanceled,
                                   &guestState, &readyError)) {
            close(descriptor);
            if (!consoleCanceled()) {
                [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                    message:readyError.localizedDescription ?: @"客体上传就绪帧无效。"
                    done:0 total:total];
            }
            return;
        }
        if (!guestReadyAcknowledged && guestState == 2) {
            if (!AcknowledgeProvisioningReady(descriptor, guestState,
                                              consoleCanceled, &readyError)) {
                close(descriptor);
                if (!consoleCanceled()) {
                    [self reportProvisioningPhase:
                        ONFKernariumLinuxProvisioningPhaseFailed
                        message:readyError.localizedDescription ?: @"无法确认客体已准备完成。"
                        done:total total:total];
                }
                return;
            }
            close(descriptor);
            if (!ONFKernariumLinuxDataDiskMarkPrepared(_dataDisk, _dataGiB))
                IDroidmonyLog("prepared receipt persist failed after guest handshake");
            [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseAlreadyPrepared
                message:@"Linux 客体已确认数据盘完成准备，未重新传输输入。"
                done:total total:total];
            return;
        }
        if (!guestReadyAcknowledged && guestState == UINT32_MAX) {
            close(descriptor);
            [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                message:@"客体状态未读到；未发送固件。"
                done:0 total:total];
            return;
        }
        if (!guestReadyAcknowledged) {
            if (guestState > 1) {
                close(descriptor);
                [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                    message:@"Linux 客体报告了未知的准备状态；未发送固件。"
                    done:0 total:total];
                return;
            }
            if (guestState == 1) {
                close(descriptor);
                [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                    message:@"客体请求恢复系统缓存，但没有可复用的固定三项 Apple 输入。"
                    done:0 total:total];
                return;
            }
            if (guestState != 0 || appleInputs.count != 3) {
                close(descriptor);
                [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                    message:@"客体需要准备数据盘，但缺少已校验的 Apple 输入；未发送数据。"
                    done:0 total:total];
                return;
            }
            if (!AcknowledgeProvisioningReady(descriptor, guestState,
                                              consoleCanceled, &readyError)) {
                close(descriptor);
                if (!consoleCanceled()) {
                    [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                        message:readyError.localizedDescription ?: @"无法确认客体上传就绪。"
                        done:0 total:total];
                }
                return;
            }
            guestReadyAcknowledged = YES;
        }
        if (!SetSocketNonBlocking(descriptor)) {
            const int code = errno;
            close(descriptor);
            [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                message:[NSString stringWithFormat:@"无法配置 provisioning console：%s。",
                         strerror(code)]
                done:0 total:total];
            return;
        }
        BOOL (^transportCanceled)(void) = consoleCanceled;
        [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseTransferring
            message:@"正在通过 virtio-console 传输三个 Apple 原始组件…"
            done:0 total:total];
        uint64_t sent = 0;
        auto lastReport = std::chrono::steady_clock::now();
        NSError *transportError = nil;
        for (NSUInteger index = 0; index < files.count; ++index) {
            NSDictionary *entry = files[index];
            NSURL *url = entry[@"url"];
            NSString *file = entry[@"file"];
            NSData *transferDigest = entry[@"transferDigest"];
            const uint64_t expected = [entry[@"bytes"] unsignedLongLongValue];
            const uint32_t nameLength = (uint32_t)strlen(file.UTF8String);
            uint8_t header[ProvisioningHeaderSize] = {};
            memcpy(header, "KFPROV01", 8);
            PutLE32(header + 8, ProvisioningVersion);
            PutLE32(header + 12, (uint32_t)ProvisioningHeaderSize);
            PutLE32(header + 16, (uint32_t)index);
            PutLE32(header + 20, 0);
            PutLE32(header + 24, nameLength);
            PutLE32(header + 28, 0);
            PutLE64(header + 32, expected);
            memcpy(header + 40, transferDigest.bytes,
                   MIN((NSUInteger)ProvisioningDigestSize, transferDigest.length));
            PutLE64(header + 88, 0);
            if (!WriteAllWithCancellation(descriptor, header, sizeof(header),
                                          transportCanceled, &transportError) ||
                !WriteAllWithCancellation(descriptor, file.UTF8String, nameLength,
                                          transportCanceled, &transportError)) break;
            const int source = open(url.fileSystemRepresentation, O_RDONLY | O_CLOEXEC);
            struct stat attributes = {};
            if (source < 0 || fstat(source, &attributes) != 0 ||
                !S_ISREG(attributes.st_mode) || attributes.st_size != (off_t)expected) {
                const int code = errno;
                if (source >= 0) close(source);
                transportError = IDroidmonyError(code ?: EIO,
                    [NSString stringWithFormat:@"Apple 输入 %@ 在传输前发生变化。", file]);
                break;
            }
            constexpr size_t chunkBytes = 4 * 1024 * 1024;
            uint8_t *buffer = (uint8_t *)malloc(chunkBytes);
            if (!buffer) {
                close(source);
                transportError = IDroidmonyError(ENOMEM, @"无法分配 Apple 输入传输缓冲区。");
                break;
            }
            uint64_t remaining = expected;
            BOOL failed = NO;
            while (remaining) {
                const size_t wanted = (size_t)MIN((uint64_t)chunkBytes, remaining);
                size_t received = 0;
                while (received < wanted) {
                    const ssize_t count = read(source, buffer + received, wanted - received);
                    if (count < 0 && errno == EINTR) continue;
                    if (count <= 0) {
                        transportError = IDroidmonyError(errno ?: EIO,
                            [NSString stringWithFormat:@"读取 Apple 输入 %@ 失败。", file]);
                        failed = YES;
                        break;
                    }
                    received += (size_t)count;
                }
                if (failed || !WriteAllWithCancellation(descriptor, buffer, received,
                                                        transportCanceled, &transportError)) {
                    failed = YES;
                    break;
                }
                sent += received;
                remaining -= received;
                const auto now = std::chrono::steady_clock::now();
                if (now - lastReport >= std::chrono::milliseconds(250) || !remaining) {
                    lastReport = now;
                    NSString *message = [NSString stringWithFormat:
                        @"正在传输 %@（%lu/3），已传 %@ / %@",
                        file, (unsigned long)(index + 1),
                        [NSByteCountFormatter stringFromByteCount:(long long)sent
                            countStyle:NSByteCountFormatterCountStyleFile],
                        [NSByteCountFormatter stringFromByteCount:(long long)total
                            countStyle:NSByteCountFormatterCountStyleFile]];
                    [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseTransferring
                                          message:message done:sent total:total];
                }
            }
            free(buffer);
            close(source);
            if (failed) break;
        }
        if (transportError || sent != total) {
            close(descriptor);
            if (!transportCanceled()) {
                [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                    message:transportError.localizedDescription ?: @"Apple 输入传输未完成。"
                    done:sent total:total];
            }
            return;
        }
        [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhasePreparing
            message:@"三个 Apple 输入已传完；客体正在校验、解包并准备持久数据盘…"
            done:total total:total];
        uint8_t completion[ProvisioningCompletionSize] = {};
        if (!ReadExactWithCancellation(descriptor, completion, sizeof(completion),
                                       transportCanceled, &transportError)) {
            close(descriptor);
            if (!transportCanceled()) {
                [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                    message:transportError.localizedDescription ?: @"未收到客体最终准备状态。"
                    done:total total:total];
            }
            return;
        }
        close(descriptor);
        const uint32_t status = GetLE32(completion + 8);
        const uint32_t reserved = GetLE32(completion + 12);
        if (memcmp(completion, "KFPACK01", 8) != 0 || reserved != 0) {
            [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                message:@"客体返回了无效的 KFPACK01 完成记录。" done:total total:total];
            return;
        }
        if (status != 0) {
            [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                message:[NSString stringWithFormat:@"客体准备失败（%u：%@）。",
                         status, ProvisioningStatusDescription(status)]
                done:total total:total];
            return;
        }
        [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhasePrepared
            message:@"Apple 输入已校验并安装，prepared 标记已持久化；ikernel 面板正在启动。"
            done:total total:total];
        if (!ONFKernariumLinuxDataDiskMarkPrepared(_dataDisk, _dataGiB))
            IDroidmonyLog("prepared receipt persist failed");
    }
}

- (NSError *)runOnWorker {
    IDroidmonyLog("worker entry memory=%u processors=%u", _memoryMiB, _processors);
    if (!RegularReadableFile(_rootfs) || !RegularReadableFile(_kernel) ||
        !RegularReadableFile(_initrd) || !_dataDisk.isFileURL) {
        return IDroidmonyError(ENOENT, @"iDroidmony rootfs、kernel、initrd 或数据盘不可读。");
    }
    NSError *diskError = nil;
    if (!CreateSparseDataDiskIfMissing(_dataDisk, _dataGiB, &diskError)) return diskError;
    NSString *frameworkPath =
        [NSBundle.mainBundle.bundleURL.path stringByAppendingPathComponent:
            @"Frameworks/machine.framework/machine"];
    auto engine = LoadEngine(frameworkPath);
    if (!engine) {
        return IDroidmonyError(5, @"无法加载内置 iDroidmony machine.framework。");
    }
    _engine = std::move(engine);

#if TARGET_OS_SIMULATOR
    return IDroidmonyError(6, @"iDroidmony 自研 JIT 引擎仅支持 iPhoneOS 设备。");
#else
    size_t jitBytes = (NSProcessInfo.processInfo.physicalMemory > (11ULL << 30))
        ? (512ULL << 20) : (256ULL << 20);
    for (;;) {
        _jitRX = nullptr;
        _jitRW = nullptr;
        const char *jitError = _engine->jit(jitBytes, &_jitRX, &_jitRW);
        if (!jitError) break;
        IDroidmonyLog("jit preparation failed bytes=%zu before dm_create: %s",
                      jitBytes, jitError);
        NSString *detail = [NSString stringWithUTF8String:jitError];
        const size_t smaller = ONFIDroidmonyJITRetryCacheBytes(detail, jitBytes);
        if (!smaller) {
            _retryAfterMappingFailure.store(ONFIDroidmonyJITNoSpace(detail));
            return IDroidmonyError(ONFIDroidmonyJITErrorCode, ONFIDroidmonyJITFailureDetail(detail, jitBytes));
        }
        IDroidmonyLog("retrying JIT preparation at %zu MiB after remap no-space; "
                      "StikDebug authorization handshake is unchanged", smaller >> 20);
        jitBytes = smaller;
    }
    _jitBytes.store(jitBytes);
    _jitReady.store(true);
    IDroidmonyLog("jit ready bytes=%zu rx=%p rw=%p", jitBytes, _jitRX, _jitRW);
    _ram = _engine->apart((size_t)_memoryMiB << 20);
    IDroidmonyLog("ram apart=%p requested=%u MiB", _ram, _memoryMiB);
    _runDirectory = [NSTemporaryDirectory() stringByAppendingPathComponent:
        [@"idroidmony-" stringByAppendingString:NSUUID.UUID.UUIDString]];
    if (![NSFileManager.defaultManager createDirectoryAtPath:_runDirectory
                                  withIntermediateDirectories:YES attributes:nil error:nil]) {
        return IDroidmonyError(EIO, @"无法创建 iDroidmony socket 运行目录。");
    }
    _serialURL = [NSURL fileURLWithPath:ConsoleLogPath()];
    if (chdir(_runDirectory.fileSystemRepresentation) != 0) {
        return IDroidmonyError(errno, @"无法进入 iDroidmony 运行目录。");
    }
    DmConfig configuration = {};
    configuration.kernel = _kernel.fileSystemRepresentation;
    configuration.initrd = _initrd.fileSystemRepresentation;
    configuration.words =
        "console=ttyAMA0 loglevel=7 panic=-1 drmy.jit=1 rdinit=/init";
    configuration.disk[0] = {"rootfs", _rootfs.fileSystemRepresentation, 1};
    configuration.disk[1] = {"data", _dataDisk.fileSystemRepresentation, 0};
    configuration.disks = 2;
    configuration.cpus = (int)_processors;
    configuration.memory = (int)_memoryMiB;
    configuration.width = (uint32_t)std::lround(_displaySize.width);
    configuration.height = (uint32_t)std::lround(_displaySize.height);
    configuration.ram = _ram;
    configuration.jit_rx = _jitRX;
    configuration.jit_rw = _jitRW;
    configuration.jit = jitBytes;
    configuration.ports[0] = "ctl";
    configuration.ports[1] = "snd";
    configuration.ports[2] = "dev";
    configuration.serial = _serialURL.fileSystemRepresentation;
    configuration.apart = _ram != nullptr;
    __attribute__((objc_precise_lifetime)) NSString *hostVulkanDriverPath = nil;
    if (_hostVulkanEnabled) {
        NSString *gpuFailure = nil;
        hostVulkanDriverPath = IDroidmonyHostVulkanDriverPath(&gpuFailure);
        if (!hostVulkanDriverPath) {
            _hostVulkanStatus.store(IDroidmonyVulkanStatus::DriverUnavailable);
            IDroidmonyLog("keeping CPU path: %s", gpuFailure.UTF8String);
        } else if (IDroidmonyMetalApertureWorks(_engine.get(), configuration.apart, &gpuFailure)) {
            configuration.vulkan = hostVulkanDriverPath.fileSystemRepresentation;
            IDroidmonyLog("Metal aperture roundtrip accepted; passing KosmicKrisp path into Venus");
        } else {
            _hostVulkanStatus.store(IDroidmonyVulkanStatus::ApertureRejected);
            IDroidmonyLog("Metal aperture roundtrip rejected Vulkan path; keeping CPU path: %s",
                          gpuFailure.UTF8String ?: "unknown Metal aperture failure");
        }
    }
    const char *accounting = getenv("OLDNEW_FIRMWARE_PERF_ACCOUNTING");
    configuration.stats = accounting && strcmp(accounting, "0") && strcmp(accounting, "off") ? 5 : 0;
    IDroidmonyLog("detailed accounting=%s", configuration.stats ? "opt-in-on" : "off");
    const int consoleDescriptor = open(configuration.serial,
        O_RDONLY | O_CREAT | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600);
    struct stat consoleStart = {};
    const BOOL consoleTracked = consoleDescriptor >= 0 &&
        fstat(consoleDescriptor, &consoleStart) == 0 && S_ISREG(consoleStart.st_mode);
    _workerRequiresReopen = YES;
    _engine->keepLoaded = true;
    const char *createError = _engine->create(&configuration);
    if (createError) {
        if (consoleDescriptor >= 0) close(consoleDescriptor);
        _jitReady.store(false);
        return IDroidmonyError(8, [NSString stringWithFormat:
            @"iDroidmony engine 创建失败：%s", createError]);
    }
    if (!consoleTracked)
        IDroidmonyLog("Linux console stop reason tracking unavailable");
    if (configuration.vulkan) {
        _hostVulkanStatus.store(IDroidmonyVulkanStatus::DriverPassedToEngine);
    }
    IDroidmonyLog("dm_create succeeded; host Vulkan path supplied=%d (driver activation not confirmed)",
                  configuration.vulkan != nullptr);
    _panelConnectorStop.store(false);
    _panelConnected.store(false);
    _panelFrameReceived.store(false);
    _provisioningStop.store(false);
    std::thread([self] { [self connectPanelLoop]; }).detach();
    std::thread([self] { [self provisioningLoop]; }).detach();
    NSString *batterySocket = @"dev";
    std::thread([self, batterySocket] {
        IDroidmonyBatteryLoop(batterySocket, ^BOOL {
            return self->_runReturned.load() || self->_batteryStop.load();
        });
    }).detach();
    IDroidmonyLog("dm_create succeeded; entering dm_run");
    _runEntered.store(true);
    const int status = _engine->run();
    _runEntered.store(false);
    IDroidmonyLog("dm_run returned raw-status=%d", status);
    _jitReady.store(false);
    const BOOL stopRequested = _stopRequested.load();
    IDroidmonyLog("dm_run exit outcome=%s status=%d",
                  stopRequested ? "host-stop-requested" : "guest-or-engine-return", status);
    NSString *reason = consoleTracked && !stopRequested
        ? ReadLinuxConsoleStopReason(consoleDescriptor, consoleStart) : nil;
    if (consoleDescriptor >= 0) close(consoleDescriptor);
    NSMutableDictionary *details = [@{
        NSLocalizedDescriptionKey: ONFIDroidmonyGuestStopDetail(status, stopRequested, reason),
        ONFIDroidmonyRawExitStatusKey: @(status),
        ONFIDroidmonyHostStopRequestedKey: @(stopRequested),
    } mutableCopy];
    if (reason) details[ONFIDroidmonyGuestStopReasonKey] = reason;
    return [NSError errorWithDomain:ONFIDroidmonyErrorDomain code:9 userInfo:details];
#endif
}

- (BOOL)displayInfoWidth:(uint32_t *)width height:(uint32_t *)height
                  stride:(uint32_t *)stride serial:(uint32_t *)serial { return NO; }
- (int)copyFrameInto:(void *)destination capacity:(size_t)capacity
                width:(uint32_t *)width height:(uint32_t *)height
               stride:(uint32_t *)stride serial:(uint32_t *)serial { return -1; }

- (BOOL)touchSlot:(unsigned)slot action:(ONFGuestTouchAction)action
      normalizedX:(double)x normalizedY:(double)y {
    if (slot >= 10 || ![self live]) return NO;
    const NSUInteger bit = NSUInteger(1) << slot;
    if (action == ONFGuestTouchActionCancel) {
        if (!(_contacts & bit)) return NO;
        IKernelPanelBridge *panel = nil;
        {
            std::lock_guard<std::mutex> hold(_engineMutex);
            panel = _panelBridge;
        }
        if (panel) (void)[panel sendTouchSlot:slot phase:IKernelPanelTouchPhaseCancel
                                            x:0 y:0];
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
    IKernelPanelBridge *panel = nil;
    {
        std::lock_guard<std::mutex> hold(_engineMutex);
        panel = _panelBridge;
    }
    if (!panel || ![panel sendTouchSlot:slot phase:(IKernelPanelTouchPhase)action x:x y:y]) {
        if (action == ONFGuestTouchActionBegin || action == ONFGuestTouchActionEnd)
            _contacts &= ~bit;
        return NO;
    }
    if (action == ONFGuestTouchActionEnd) _contacts &= ~bit;
    return YES;
}

- (void)cancelAllTouches {
    for (unsigned slot = 0; _contacts && slot < 10; ++slot)
        [self touchSlot:slot action:ONFGuestTouchActionCancel normalizedX:0 normalizedY:0];
}

- (BOOL)tabletAction:(ONFGuestTabletAction)action
         normalizedX:(double)x normalizedY:(double)y { return NO; }
- (BOOL)home { return NO; }

- (BOOL)pause {
    if (![self isRunning] || _stopRequested.load() || _pauseRequested) return NO;
    [self cancelAllTouches];
    _pauseRequested = YES;
    std::lock_guard<std::mutex> hold(_engineMutex);
    if (_engine && _engine->hold) _engine->hold(1);
    return YES;
}

- (BOOL)resume {
    if (![self live] || _stopRequested.load() || !_pauseRequested) return NO;
    _pauseRequested = NO;
    std::lock_guard<std::mutex> hold(_engineMutex);
    if (_engine && _engine->hold) _engine->hold(0);
    return YES;
}

- (BOOL)cancelPendingStart {
    if (_state == ONFGuestRuntimeStateCreated) {
        [self finish:nil];
        return YES;
    }
    return NO;
}

- (BOOL)shutdown {
    if (![self live] || !_runEntered.load() || _stopRequested.load()) return NO;
    [self cancelAllTouches];
    _stopRequested.store(true);
    _panelConnectorStop.store(true);
    _provisioningStop.store(true);
    std::lock_guard<std::mutex> hold(_engineMutex);
    if (_engine && _engine->stop) {
        _engine->stop();
        if (_pauseRequested) {
            _engine->hold(0);
            _pauseRequested = NO;
        }
    }
    return YES;
}
@end

extern "C" id<ONFGuestRuntimeBackend> ONFMakeIDroidmonyRuntime(
    ONFKernariumLinuxRuntimeConfiguration configuration, NSError **error) {
    NSError *problem = nil;
    if (!NSThread.isMainThread) {
        problem = IDroidmonyError(EDEADLK, @"iDroidmony runtime 必须在主线程创建。");
    } else if (configuration.bootShape != ONFKernariumLinuxBootShapeImageDisk) {
        problem = IDroidmonyError(EINVAL, @"iDroidmony 只支持 compact-image-boot 包。");
    } else if (!RegularReadableFile(configuration.imageURL) ||
               !RegularReadableFile(configuration.kernelURL) ||
               !RegularReadableFile(configuration.initrdURL) ||
               !configuration.dataDiskURL.isFileURL) {
        problem = IDroidmonyError(EINVAL,
            @"iDroidmony 需要可读的 EROFS rootfs、Linux Image、initrd 与数据盘路径。");
    } else if (configuration.guestMemoryMiB < 2048 ||
               configuration.guestMemoryMiB > 8192 ||
               configuration.guestProcessorCount == 0 ||
               configuration.guestProcessorCount > 4 ||
               configuration.displayWidth < 320 || configuration.displayWidth > 4096 ||
               configuration.displayHeight < 320 || configuration.displayHeight > 4096 ||
               configuration.dotsPerInch < 72 || configuration.dotsPerInch > 640) {
        problem = IDroidmonyError(EINVAL,
            @"iDroidmony 内存、CPU 或显示参数超出支持范围。");
    } else {
        return [[ONFIDroidmonyRuntime alloc]
            initWithRootfs:configuration.imageURL
                    kernel:configuration.kernelURL
                    initrd:configuration.initrdURL
                  dataDisk:configuration.dataDiskURL
                    dataGiB:configuration.dataDiskGiB
                appleInputs:configuration.appleInputs ?: @[]
       provisioningObserver:configuration.provisioningObserver
                      size:CGSizeMake(configuration.displayWidth,
                                      configuration.displayHeight)
                       dpi:configuration.dotsPerInch
                    memory:configuration.guestMemoryMiB
                processors:configuration.guestProcessorCount
      hostVulkanEnabled:configuration.enableIDroidmonyHostVulkan != 0
      guestGPUPayloadVerified:configuration.idroidmonyGuestGPUPayloadVerified != 0];
    }
    if (error) *error = problem;
    return nil;
}
