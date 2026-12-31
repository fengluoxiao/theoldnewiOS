// SPDX-License-Identifier: GPL-2.0-or-later
#import "KernariumLinuxRuntime.h"
#import "KernariumRuntimeLoader.h"
#import "IKernelPanelBridge.h"
#import <MetalKit/MetalKit.h>
#import <TargetConditionals.h>
#import <UIKit/UIKit.h>
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <sys/stat.h>
#import <unistd.h>
#include <atomic>
#include <array>
#include <cstdarg>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <memory>
#include <mutex>
#include <thread>

namespace {
std::atomic<int> LinuxConsoleLogDescriptor{-1};

static void LinuxRuntimeLog(const char *format, ...) {
    fputs("[KERNARIUM-LINUX] ", stderr);
    va_list arguments;
    va_start(arguments, format);
    vfprintf(stderr, format, arguments);
    va_end(arguments);
    fputc('\n', stderr);
    fflush(stderr);
}

static void WriteLinuxConsoleLog(int descriptor, const void *bytes, size_t length) {
    const uint8_t *cursor = static_cast<const uint8_t *>(bytes);
    while (descriptor >= 0 && length) {
        const ssize_t written = write(descriptor, cursor, length);
        if (written > 0) {
            cursor += written;
            length -= static_cast<size_t>(written);
            continue;
        }
        if (written < 0 && errno == EINTR) continue;
        break;
    }
}

static void OpenLinuxConsoleLog(void) {
    if (LinuxConsoleLogDescriptor.load() >= 0) return;
    NSArray<NSString *> *directories =
        NSSearchPathForDirectoriesInDomains(NSDocumentDirectory, NSUserDomainMask, YES);
    NSString *directory = directories.firstObject;
    if (!directory.length) return;
    NSString *path = [directory stringByAppendingPathComponent:@"Firmware-linux-console.log"];
    const int descriptor = open(path.fileSystemRepresentation,
                                O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
    if (descriptor < 0) return;
    static const char attached[] =
        "[LINUX-CONSOLE] capture=attached; kernel and guest output follows\n";
    WriteLinuxConsoleLog(descriptor, attached, sizeof(attached) - 1);
    LinuxConsoleLogDescriptor.store(descriptor);
}

static void AppendLinuxConsoleLog(const void *bytes, size_t length) {
    const int descriptor = LinuxConsoleLogDescriptor.load();
    if (descriptor >= 0 && bytes && length)
        WriteLinuxConsoleLog(descriptor, bytes, length);
}

static void ConfigureLinuxMesaShaderCache(void) {
    if (getenv("MESA_SHADER_CACHE_DISABLE") != nullptr) return;
    if (const char *existing = getenv("MESA_SHADER_CACHE_DIR"); existing && *existing) {
        if (getenv("MESA_SHADER_CACHE_MAX_SIZE") == nullptr)
            setenv("MESA_SHADER_CACHE_MAX_SIZE", "64M", 0);
        return;
    }
    NSArray<NSString *> *directories =
        NSSearchPathForDirectoriesInDomains(NSCachesDirectory, NSUserDomainMask, YES);
    NSString *base = directories.firstObject;
    NSString *bundle = NSBundle.mainBundle.bundleIdentifier;
    if (!base.length || !bundle.length) {
        setenv("MESA_SHADER_CACHE_DISABLE", "true", 0);
        return;
    }
    NSString *path = [base stringByAppendingPathComponent:bundle];
    NSError *problem = nil;
    if (![NSFileManager.defaultManager createDirectoryAtPath:path
                                  withIntermediateDirectories:YES
                                                   attributes:nil
                                                        error:&problem]) {
        LinuxRuntimeLog("Mesa shader cache unavailable path=%s error=%s",
                        path.fileSystemRepresentation,
                        problem.localizedDescription.UTF8String ?: "unknown");
        setenv("MESA_SHADER_CACHE_DISABLE", "true", 0);
        return;
    }
    setenv("MESA_SHADER_CACHE_DIR", path.fileSystemRepresentation, 0);
    setenv("MESA_SHADER_CACHE_MAX_SIZE", "64M", 0);
    LinuxRuntimeLog("Mesa shader cache path=%s limit=64M", path.fileSystemRepresentation);
}

NSError *LinuxRuntimeError(NSInteger code, NSString *message) {
    return [NSError errorWithDomain:@"OldNewFirmware.KernariumLinux" code:code
                           userInfo:@{NSLocalizedDescriptionKey: message}];
}

BOOL UsableUBDPath(NSString *path) {
    if (!path.length) return NO;
    const char *bytes = path.fileSystemRepresentation;
    if (!bytes || !*bytes) return NO;
    for (const unsigned char *cursor = (const unsigned char *)bytes; *cursor; ++cursor) {
        switch (*cursor) {
        case ' ': case '\t': case '\n': case '\v': case '\f': case '\r':
        case 0xA0: case '"': case ',': case ':':
            return NO;
        default:
            break;
        }
    }
    return YES;
}

static NSString *PreparedDataDiskEncodedKey(const uint8_t raw[16]) {
    static const char alphabet[] = "0123456789abcdef";
    char encoded[33] = {};
    unsigned nonzero = 0;
    for (size_t index = 0; index < 16; ++index) {
        nonzero |= raw[index];
        encoded[index * 2] = alphabet[raw[index] >> 4];
        encoded[index * 2 + 1] = alphabet[raw[index] & 15];
    }
    return nonzero ? [NSString stringWithUTF8String:encoded] : nil;
}

static NSString *PreparedDataDiskGUID(NSURL *dataDiskURL) {
    if (!dataDiskURL.isFileURL || !dataDiskURL.path.isAbsolutePath) return nil;
    const int descriptor = open(dataDiskURL.fileSystemRepresentation,
                                O_RDONLY | O_CLOEXEC);
    if (descriptor < 0) return nil;
    uint8_t raw[16] = {};
    const ssize_t count = pread(descriptor, raw, sizeof(raw), 512 + 56);
    close(descriptor);
    if (count != (ssize_t)sizeof(raw)) return nil;
    return PreparedDataDiskEncodedKey(raw);
}

static NSString *PreparedDataDiskReceiptKey(NSURL *dataDiskURL, uint32_t dataGiB) {
    if (!dataDiskURL.isFileURL || !dataDiskURL.path.isAbsolutePath ||
        dataGiB == 0 || dataGiB > 2048) return nil;
    const uint64_t expectedBytes = (uint64_t)dataGiB << 30;
    const int descriptor = open(dataDiskURL.fileSystemRepresentation,
                                O_RDWR | O_CLOEXEC);
    if (descriptor < 0) return nil;
    struct stat attributes = {};
    uint8_t gptSignature[8] = {};
    uint8_t superblock[136] = {};
    uint8_t raw[16] = {};
    if (fstat(descriptor, &attributes) != 0 ||
        !S_ISREG(attributes.st_mode) ||
        attributes.st_size != (off_t)expectedBytes) {
        close(descriptor);
        return nil;
    }
    const BOOL gpt =
        pread(descriptor, gptSignature, sizeof(gptSignature), 512) ==
            (ssize_t)sizeof(gptSignature) &&
        memcmp(gptSignature, "EFI PART", sizeof(gptSignature)) == 0;
    if (gpt) {
        const ssize_t count = pread(descriptor, raw, sizeof(raw), 512 + 56);
        NSString *existing = count == (ssize_t)sizeof(raw)
            ? PreparedDataDiskEncodedKey(raw) : nil;
        close(descriptor);
        return existing;
    }
    const BOOL kernariumExt4 =
        pread(descriptor, superblock, sizeof(superblock), 1024) ==
            (ssize_t)sizeof(superblock) &&
        superblock[56] == 0x53 && superblock[57] == 0xef &&
        memcmp(superblock + 120, "kernarium-data", 14) == 0 &&
        superblock[134] == 0 && superblock[135] == 0;
    if (!kernariumExt4) {
        close(descriptor);
        return nil;
    }
    if (pread(descriptor, raw, sizeof(raw), 512 + 56) == (ssize_t)sizeof(raw)) {
        NSString *concurrent = PreparedDataDiskEncodedKey(raw);
        if (concurrent) {
            close(descriptor);
            return concurrent;
        }
    }
    for (;;) {
        arc4random_buf(raw, sizeof(raw));
        if (PreparedDataDiskEncodedKey(raw)) break;
    }
    BOOL persisted =
        pwrite(descriptor, raw, sizeof(raw), 512 + 56) == (ssize_t)sizeof(raw) &&
        fsync(descriptor) == 0;
    close(descriptor);
    return persisted ? PreparedDataDiskEncodedKey(raw) : nil;
}

static NSString *PreparedDataDiskReceiptPath(void) {
    NSArray<NSString *> *directories =
        NSSearchPathForDirectoriesInDomains(NSLibraryDirectory, NSUserDomainMask, YES);
    NSString *library = directories.firstObject;
    return library.length ? [library stringByAppendingPathComponent:
        @"Kernarium-Linux-Prepared.plist"] : nil;
}

static NSDictionary *ReadPreparedDataDiskReceipts(void) {
    NSString *path = PreparedDataDiskReceiptPath();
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

static BOOL WritePreparedDataDiskReceipts(NSDictionary *receipts) {
    NSString *path = PreparedDataDiskReceiptPath();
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

static void ForgetPreparedDataDisk(NSURL *dataDiskURL) {
    NSString *guid = PreparedDataDiskGUID(dataDiskURL);
    if (!guid) return;
    NSDictionary *receipts = ReadPreparedDataDiskReceipts();
    if (!receipts[guid]) return;
    NSMutableDictionary *remaining = [receipts mutableCopy];
    [remaining removeObjectForKey:guid];
    (void)WritePreparedDataDiskReceipts(remaining.copy);
}

BOOL UsableImageInitPath(NSString *path) {
    if (![path isKindOfClass:NSString.class] || !path.length) return NO;
    const char *bytes = path.fileSystemRepresentation;
    const size_t length = strlen(bytes);
    if (!bytes || !length || length > 255 || bytes[0] != '/') return NO;
    for (const unsigned char *cursor = (const unsigned char *)bytes; *cursor; ++cursor) {
        if (*cursor <= ' ' || *cursor >= 0x7f || *cursor == '"') return NO;
    }
    return YES;
}

BOOL IsExt4Name(NSURL *url) {
    return [url.pathExtension caseInsensitiveCompare:@"ext4"] == NSOrderedSame;
}

BOOL SameFile(NSURL *firstURL, NSURL *secondURL) {
    struct stat first = {};
    struct stat second = {};
    return lstat(firstURL.fileSystemRepresentation, &first) == 0 &&
           lstat(secondURL.fileSystemRepresentation, &second) == 0 &&
           first.st_dev == second.st_dev && first.st_ino == second.st_ino;
}

BOOL ValidateLinuxPaths(NSURL *rootfs, NSURL *overlay, NSError **error) {
    NSFileManager *files = NSFileManager.defaultManager;
    NSNumber *rootRegular = nil;
    NSNumber *overlayRegular = nil;
    NSNumber *rootSize = nil;
    NSNumber *overlaySize = nil;
    NSError *problem = nil;
    const BOOL rootOK = rootfs.isFileURL &&
        [rootfs getResourceValue:&rootRegular forKey:NSURLIsRegularFileKey error:&problem] &&
        [rootfs getResourceValue:&rootSize forKey:NSURLFileSizeKey error:nil] &&
        rootRegular.boolValue && rootSize.unsignedLongLongValue > 0 &&
        [files isReadableFileAtPath:rootfs.path] && UsableUBDPath(rootfs.path);
    if (!rootOK) {
        if (error) *error = LinuxRuntimeError(1,
            [NSString stringWithFormat:@"Kernarium Linux rootfs 必须是可读普通镜像文件，且路径不能含空格、引号、逗号或冒号（%@）。",
             problem.localizedDescription ?: rootfs.path ?: @"(nil)"]);
        return NO;
    }
    if (IsExt4Name(rootfs)) {
        NSDictionary *attributes = [files attributesOfItemAtPath:rootfs.path error:&problem];
        const NSUInteger writeBits =
            [attributes[NSFilePosixPermissions] unsignedIntegerValue] & 0222;
        if (!attributes || writeBits != 0) {
            if (error) *error = LinuxRuntimeError(2,
                [NSString stringWithFormat:@"Kernarium Linux .ext4 rootfs 必须清除全部写权限位（%@）。",
                 problem.localizedDescription ?: rootfs.path ?: @"(nil)"]);
            return NO;
        }
    }
    problem = nil;
    const BOOL overlayOK = overlay.isFileURL &&
        [overlay getResourceValue:&overlayRegular forKey:NSURLIsRegularFileKey error:&problem] &&
        [overlay getResourceValue:&overlaySize forKey:NSURLFileSizeKey error:nil] &&
        overlayRegular.boolValue && overlaySize.unsignedLongLongValue > 0 &&
        [files isWritableFileAtPath:overlay.path] && UsableUBDPath(overlay.path);
    if (!overlayOK) {
        if (error) *error = LinuxRuntimeError(3,
            [NSString stringWithFormat:@"Kernarium Linux overlay 必须是非空的可写普通文件，且路径不能含空格、引号、逗号或冒号（%@）。",
             problem.localizedDescription ?: overlay.path ?: @"(nil)"]);
        return NO;
    }
    if (SameFile(rootfs, overlay)) {
        if (error) *error = LinuxRuntimeError(4, @"Kernarium Linux rootfs 与 overlay 不能指向同一文件。");
        return NO;
    }
    return YES;
}

BOOL ValidateImageDiskPaths(NSURL *image, NSString *imageInit, NSURL *dataDisk,
                            uint32_t dataGiB, uint32_t dataLayout, NSError **error) {
    NSFileManager *files = NSFileManager.defaultManager;
    NSNumber *imageRegular = nil;
    NSNumber *imageSize = nil;
    NSError *problem = nil;
    const BOOL imageOK = image.isFileURL && image.path.isAbsolutePath &&
        [image getResourceValue:&imageRegular forKey:NSURLIsRegularFileKey error:&problem] &&
        [image getResourceValue:&imageSize forKey:NSURLFileSizeKey error:nil] &&
        imageRegular.boolValue && imageSize.unsignedLongLongValue > 0 &&
        [files isReadableFileAtPath:image.path] && UsableUBDPath(image.path);
    if (!imageOK) {
        if (error) *error = LinuxRuntimeError(12,
            [NSString stringWithFormat:@"Kernarium Linux EROFS 必须是可读普通镜像，且路径不能含空格、引号、逗号或冒号（%@）。",
             problem.localizedDescription ?: image.path ?: @"(nil)"]);
        return NO;
    }
    if (imageInit && !UsableImageInitPath(imageInit)) {
        if (error) *error = LinuxRuntimeError(13,
            @"Kernarium image_init 必须为空或镜像内的绝对 ASCII 路径，且不能含空白或引号。");
        return NO;
    }
    if (dataGiB != 0 && (dataGiB < 16 || dataGiB > 2048)) {
        if (error) *error = LinuxRuntimeError(14,
            @"Kernarium Linux 数据盘容量必须为 0（运行时默认 32 GiB）或 16–2048 GiB。");
        return NO;
    }
    if (dataLayout != 0 && dataLayout != 2) {
        if (error) *error = LinuxRuntimeError(15,
            @"Kernarium Linux 数据盘布局必须为 API 65 的 legacy 布局 2。");
        return NO;
    }
    const BOOL dataPathShape = dataDisk.isFileURL && dataDisk.path.isAbsolutePath &&
        UsableUBDPath(dataDisk.path);
    if (!dataPathShape) {
        if (error) *error = LinuxRuntimeError(16,
            @"Kernarium Linux 数据盘路径必须是不含空白、引号、逗号或冒号的绝对路径。");
        return NO;
    }
    struct stat attributes = {};
    if (lstat(dataDisk.fileSystemRepresentation, &attributes) == 0) {
        if (!S_ISREG(attributes.st_mode)) {
            if (error) *error = LinuxRuntimeError(17,
                @"Kernarium Linux 数据盘必须是普通文件，不能是目录或符号链接。");
            return NO;
        }
        if (![files isReadableFileAtPath:dataDisk.path] ||
            ![files isWritableFileAtPath:dataDisk.path]) {
            if (error) *error = LinuxRuntimeError(18,
                @"Kernarium Linux 数据盘必须可读写。");
            return NO;
        }
    } else if (errno == ENOENT) {
        NSURL *parent = dataDisk.URLByDeletingLastPathComponent;
        NSNumber *directory = nil;
        if (![parent getResourceValue:&directory forKey:NSURLIsDirectoryKey error:&problem] ||
            !directory.boolValue || ![files isWritableFileAtPath:parent.path]) {
            if (error) *error = LinuxRuntimeError(19,
                [NSString stringWithFormat:@"Kernarium Linux 数据盘父目录不存在或不可写（%@）。",
                 problem.localizedDescription ?: parent.path ?: @"(nil)"]);
            return NO;
        }
    } else {
        if (error) *error = LinuxRuntimeError(20,
            [NSString stringWithFormat:@"无法检查 Kernarium Linux 数据盘：%s。", strerror(errno)]);
        return NO;
    }
    if (SameFile(image, dataDisk)) {
        if (error) *error = LinuxRuntimeError(21,
            @"Kernarium Linux EROFS 与数据盘不能指向同一文件。");
        return NO;
    }
    return YES;
}

constexpr uint32_t ProvisioningUploadPort = 27043;
constexpr uint32_t ProvisioningVersion = 1;
constexpr size_t ProvisioningHeaderSize = 96;
constexpr size_t ProvisioningCompletionSize = 16;
constexpr size_t ProvisioningDigestSize = 48;

struct PinnedAppleInput {
    const char *component;
    const char *file;
    uint64_t bytes;
    const char *manifestSHA384;
    bool aea;
};

constexpr PinnedAppleInput PinnedAppleInputs[] = {
    {
        "DeviceTree",
        "DeviceTree.n841ap.im4p",
        37026ULL,
        "2822c463c4e98fb2f9a74b25faf699cfc9ad7299e50977e3f60301c16903e13a62f802e722ba54a3d5867ff975dd65e4",
        false,
    },
    {
        "Cryptex1,SystemOS",
        "094-32062-048.dmg.aea",
        1677721600ULL,
        "f88a1e6d804e9436c8a1bb428b530bd89005db7795f3b2103fb8c80eb71f68ab6d6c27ba94985fa1e95c0ce3b1a71cbb",
        true,
    },
    {
        "OS",
        "094-31934-048.dmg.aea",
        6576668672ULL,
        "29a745ad915645f616561d617d16b48116a8ba4fab38012a70633a577eac6a8522e4babe7b5bd4f1d1a31798eae9eb39",
        true,
    },
};
static_assert(sizeof(PinnedAppleInputs) / sizeof(PinnedAppleInputs[0]) == 3);

uint64_t PinnedAppleInputTotalBytes() {
    uint64_t total = 0;
    for (const auto &input : PinnedAppleInputs) total += input.bytes;
    return total;
}

void PutLE32(uint8_t *bytes, uint32_t value) {
    for (unsigned index = 0; index < 4; ++index)
        bytes[index] = (uint8_t)(value >> (index * 8));
}

void PutLE64(uint8_t *bytes, uint64_t value) {
    for (unsigned index = 0; index < 8; ++index)
        bytes[index] = (uint8_t)(value >> (index * 8));
}

uint32_t GetLE32(const uint8_t *bytes) {
    uint32_t value = 0;
    for (unsigned index = 0; index < 4; ++index)
        value |= (uint32_t)bytes[index] << (index * 8);
    return value;
}

BOOL DecodeHexDigest(NSString *hex, uint8_t digest[ProvisioningDigestSize]) {
    if (![hex isKindOfClass:NSString.class] || hex.length != ProvisioningDigestSize * 2)
        return NO;
    const char *bytes = hex.UTF8String;
    if (!bytes) return NO;
    for (size_t index = 0; index < ProvisioningDigestSize; ++index) {
        unsigned value = 0;
        for (size_t nibble = 0; nibble < 2; ++nibble) {
            const char character = bytes[index * 2 + nibble];
            unsigned digit;
            if (character >= '0' && character <= '9') digit = (unsigned)(character - '0');
            else if (character >= 'a' && character <= 'f') digit = (unsigned)(character - 'a' + 10);
            else return NO;
            value = (value << 4) | digit;
        }
        digest[index] = (uint8_t)value;
    }
    return YES;
}

BOOL SetSocketNonBlocking(int descriptor) {
    const int flags = fcntl(descriptor, F_GETFL, 0);
    return flags >= 0 && fcntl(descriptor, F_SETFL, flags | O_NONBLOCK) == 0;
}

BOOL WaitForSocket(int descriptor, short events, BOOL (^canceled)(void)) {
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

BOOL WriteAllWithCancellation(int descriptor, const void *bytes, size_t length,
                              BOOL (^canceled)(void), NSError **error) {
    const uint8_t *cursor = (const uint8_t *)bytes;
    while (length) {
        if (canceled()) {
            if (error) *error = LinuxRuntimeError(ECANCELED, @"Apple 输入传输已停止。");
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
                if (error) *error = LinuxRuntimeError(errno ?: EIO,
                    [NSString stringWithFormat:@"Apple 输入传输写入失败：%s。", strerror(errno)]);
                return NO;
            }
            continue;
        }
        if (error) *error = LinuxRuntimeError(errno ?: EIO,
            [NSString stringWithFormat:@"Apple 输入传输写入失败：%s。", strerror(errno)]);
        return NO;
    }
    return YES;
}

BOOL ReadExactWithCancellation(int descriptor, void *bytes, size_t length,
                                BOOL (^canceled)(void), NSError **error) {
    uint8_t *cursor = (uint8_t *)bytes;
    while (length) {
        if (canceled()) {
            if (error) *error = LinuxRuntimeError(ECANCELED, @"等待客体准备结果已停止。");
            return NO;
        }
        const ssize_t count = recv(descriptor, cursor, length, 0);
        if (count > 0) {
            cursor += (size_t)count;
            length -= (size_t)count;
            continue;
        }
        if (count == 0) {
            if (error) *error = LinuxRuntimeError(ECONNRESET, @"客体在返回最终状态前关闭了 27043 连接。");
            return NO;
        }
        if (errno == EINTR) continue;
        if (errno == EAGAIN || errno == EWOULDBLOCK) {
            if (!WaitForSocket(descriptor, POLLIN, canceled)) {
                if (error) *error = LinuxRuntimeError(errno ?: EIO,
                    [NSString stringWithFormat:@"读取客体准备结果失败：%s。", strerror(errno)]);
                return NO;
            }
            continue;
        }
        if (error) *error = LinuxRuntimeError(errno ?: EIO,
            [NSString stringWithFormat:@"读取客体准备结果失败：%s。", strerror(errno)]);
        return NO;
    }
    return YES;
}

NSString *ProvisioningStatusDescription(uint32_t status) {
    switch (status) {
    case 0: return @"准备完成";
    case 1: return @"请求头无效";
    case 2: return @"Apple 输入顺序不匹配";
    case 3: return @"Apple 输入文件名不匹配";
    case 4: return @"Apple 输入大小不匹配";
    case 5: return @"请求中的传输摘要与组件摘要策略不符";
    case 6: return @"客体 SHA-384 校验失败";
    case 7: return @"客体写入固件临时文件或离线 FCS 密钥缓存失败";
    case 8: return @"vsock 传输错误";
    case 9: return @"客体无法启动 fwprep";
    case 10: return @"fwprep 安装失败";
    case 11: return @"客体清理临时输入失败";
    case 12: return @"客体写入 prepared 标记失败";
    case 13: return @"客体 prepared 状态校验失败";
    default: return @"未知客体错误";
    }
}
}

@interface ONFKernariumLinuxRuntime : NSObject <ONFGuestRuntimeBackend>
- (instancetype)initWithDevice:(id<MTLDevice>)device
                     bootShape:(ONFKernariumLinuxBootShape)bootShape
                         rootfs:(NSURL *)rootfs
                        overlay:(NSURL *)overlay
                         image:(NSURL *)image
                     imageInit:(NSString *)imageInit
                      dataDisk:(NSURL *)dataDisk
                      dataGiB:(uint32_t)dataGiB
                    dataLayout:(uint32_t)dataLayout
                     appleInputs:(NSArray<NSDictionary *> *)appleInputs
            provisioningObserver:(id<ONFKernariumLinuxProvisioningObserver>)observer
                           size:(CGSize)size
                           dpi:(uint32_t)dpi
                         memory:(uint32_t)memoryMiB
                     processors:(uint32_t)processors;
- (BOOL)live;
- (void)cancelAllTouches;
- (nullable NSError *)runOnWorker;
- (void)connectPanelLoop;
- (void)provisioningLoop;
- (void)reportProvisioningPhase:(ONFKernariumLinuxProvisioningPhase)phase
                        message:(NSString *)message
                           done:(uint64_t)done
                          total:(uint64_t)total;
- (void)scheduleControlTick;
@end

// Kernarium's runtime loader is process-global and supports one selected
// flavour per process. Keep one Linux guest claim until the runtime returns.
static ONFKernariumLinuxRuntime *ActiveKernariumLinuxRuntime;
static BOOL KernariumLinuxRequiresReopen;
static std::mutex LinuxMemorySnapshotMutex;
static ONFKernariumLinuxMemorySnapshot LinuxMemorySnapshot = {};

BOOL ONFKernariumLinuxReadMemorySnapshot(ONFKernariumLinuxMemorySnapshot *snapshot) {
    if (!snapshot) return NO;
    std::lock_guard<std::mutex> hold(LinuxMemorySnapshotMutex);
    *snapshot = LinuxMemorySnapshot;
    return snapshot->available != 0;
}

BOOL ONFKernariumLinuxJITMatchesPrepared(uint32_t guestMemoryMiB,
                                         uint32_t guestProcessorCount) {
    return kernarium_runtime_loader_jit_matches_prepared(
        guestMemoryMiB, guestProcessorCount) != 0;
}

@implementation ONFKernariumLinuxRuntime {
    MTKView *_display;
    ONFKernariumLinuxBootShape _bootShape;
    NSURL *_rootfs;
    NSURL *_overlay;
    NSURL *_image;
    NSString *_imageInit;
    NSURL *_dataDisk;
    uint32_t _dataGiB;
    uint32_t _dataLayout;
    NSArray<NSDictionary *> *_appleInputs;
    __weak id<ONFKernariumLinuxProvisioningObserver> _provisioningObserver;
    CGSize _displaySize;
    uint32_t _dpi;
    uint32_t _memoryMiB;
    uint32_t _processors;
    dispatch_queue_t _controls;
    ONFGuestRuntimeState _state;
    NSUInteger _contacts;
    uint32_t _bootIndex;
    uint64_t _lastPresented;
    BOOL _pauseRequested;
    NSUInteger _pendingResumes;
    BOOL _stopRequested;
    BOOL _ready;
    BOOL _workerRequiresReopen;
    BOOL _attemptedStopSync;
    BOOL _reportedDeferredLayout;
    std::atomic_bool _jitReady;
    std::atomic_bool _skipRun;
    std::atomic_bool _runReturned;
    std::atomic_bool _panelConnectorStop;
    std::atomic_bool _panelConnected;
    std::atomic_bool _provisioningStop;
    std::atomic_bool _panelFrameReceived;
    std::mutex _panelMutex;
    IKernelPanelBridge *_panelBridge;
    UIView *_panelView;
}

@synthesize stateChanged = _stateChanged, stopped = _stopped;

- (instancetype)initWithDevice:(id<MTLDevice>)device
                     bootShape:(ONFKernariumLinuxBootShape)bootShape
                         rootfs:(NSURL *)rootfs
                        overlay:(NSURL *)overlay
                         image:(NSURL *)image
                     imageInit:(NSString *)imageInit
                      dataDisk:(NSURL *)dataDisk
                      dataGiB:(uint32_t)dataGiB
                    dataLayout:(uint32_t)dataLayout
                    appleInputs:(NSArray<NSDictionary *> *)appleInputs
           provisioningObserver:(id<ONFKernariumLinuxProvisioningObserver>)observer
                           size:(CGSize)size
                           dpi:(uint32_t)dpi
                         memory:(uint32_t)memoryMiB
                     processors:(uint32_t)processors {
    if ((self = [super init])) {
        _display = [[MTKView alloc] initWithFrame:CGRectZero device:device];
        _display.userInteractionEnabled = NO;
        _display.autoResizeDrawable = NO;
        _display.drawableSize = size;
        _display.backgroundColor = UIColor.blackColor;
        _bootShape = bootShape;
        _rootfs = rootfs;
        _overlay = overlay;
        _image = image;
        _imageInit = [imageInit copy];
        _dataDisk = dataDisk;
        _dataGiB = dataGiB;
        _dataLayout = dataLayout;
        _appleInputs = [appleInputs copy];
        _provisioningObserver = observer;
        _displaySize = size;
        _dpi = dpi;
        _memoryMiB = memoryMiB;
        _processors = processors;
        _state = ONFGuestRuntimeStateCreated;
        _jitReady.store(false);
        _skipRun.store(false);
        _runReturned.store(false);
        _panelConnected.store(false);
        _provisioningStop.store(false);
        _controls = dispatch_queue_create("org.oldnewios.kernarium-linux.control", DISPATCH_QUEUE_SERIAL);
    }
    return self;
}

- (NSInteger)maximumContacts { return KERNARIUM_RUNTIME_TOUCH_CONTACTS; }
- (UIView *)nativeDisplayView { return _display; }
- (CGSize)nativeGuestDisplaySize { return _displaySize; }
- (BOOL)isExecutionPrepared { return _jitReady.load() && [self live]; }
- (BOOL)isReady {
    const BOOL displayReady = _bootShape == ONFKernariumLinuxBootShapeImageDisk
        ? _panelConnected.load() && _panelFrameReceived.load()
        : _ready && _panelFrameReceived.load();
    return displayReady && !_pauseRequested &&
           _pendingResumes == 0 && !_stopRequested && [self live];
}
- (BOOL)isRunning { return _state == ONFGuestRuntimeStateRunning && [self live]; }
- (BOOL)live { return ActiveKernariumLinuxRuntime == self && !_runReturned.load(); }

- (void)publish:(ONFGuestRuntimeState)state {
    if (_state == state) return;
    _state = state;
    LinuxRuntimeLog("state=%ld", (long)state);
    if (self.stateChanged) self.stateChanged(state);
}

- (void)reportProvisioningPhase:(ONFKernariumLinuxProvisioningPhase)phase
                        message:(NSString *)message
                           done:(uint64_t)done
                          total:(uint64_t)total {
    dispatch_async(dispatch_get_main_queue(), ^{
        id<ONFKernariumLinuxProvisioningObserver> observer = self->_provisioningObserver;
        if (!observer) return;
        [observer kernariumLinuxProvisioningPhase:phase message:message done:done total:total];
    });
}

- (void)finish:(NSError *)error {
    LinuxRuntimeLog("finish previous-state=%ld error-code=%ld message=%s",
                    (long)_state, (long)error.code,
                    error.localizedDescription.UTF8String ?: "none");
    _ready = NO;
    _jitReady.store(false);
    _panelConnectorStop.store(true);
    _provisioningStop.store(true);
    _panelConnected.store(false);
    _panelFrameReceived.store(false);
    _contacts = 0;
    IKernelPanelBridge *panel = nil;
    {
        std::lock_guard<std::mutex> hold(_panelMutex);
        panel = _panelBridge;
        _panelBridge = nil;
    }
    [panel stop];
    dispatch_async(dispatch_get_main_queue(), ^{
        [self->_panelView removeFromSuperview];
        self->_panelView = nil;
    });
    if (ActiveKernariumLinuxRuntime == self) ActiveKernariumLinuxRuntime = nil;
    [self publish:error ? ONFGuestRuntimeStateFailed : ONFGuestRuntimeStateExited];
    if (self.stopped) self.stopped(error);
}

- (void)nativeDisplayViewDidLayout:(UIView *)view {
    if (_state != ONFGuestRuntimeStateCreated || view != _display || !view.window ||
        CGRectIsEmpty(view.bounds)) {
        if (_state == ONFGuestRuntimeStateCreated && !_reportedDeferredLayout) {
            _reportedDeferredLayout = YES;
            fprintf(stderr, "[KERNARIUM-LINUX-DISPLAY] deferred own-view=%d in-window=%d bounds=%.0fx%.0f\n",
                    view == _display, view.window != nil, view.bounds.size.width,
                    view.bounds.size.height);
            fflush(stderr);
        }
        return;
    }
    _reportedDeferredLayout = NO;
    LinuxRuntimeLog("display accepted shape=%u own-view=%d in-window=%d bounds=%.0fx%.0f "
                    "memory=%u processors=%u",
                    (unsigned)_bootShape, view == _display, view.window != nil,
                    view.bounds.size.width, view.bounds.size.height,
                    _memoryMiB, _processors);
    if (KernariumLinuxRequiresReopen) {
        [self finish:LinuxRuntimeError(3, @"上次 Kernarium Linux 退出未确认；请重开宿主后再运行。")];
        return;
    }
    if (ActiveKernariumLinuxRuntime) {
        [self finish:LinuxRuntimeError(4, @"当前宿主进程已有 Kernarium Linux 会话。")];
        return;
    }
    OpenLinuxConsoleLog();
    ConfigureLinuxMesaShaderCache();
    kernarium_runtime_loader_set_bounded_console_output_handler(
        ^(const void *bytes, size_t length, uint64_t epoch) {
            (void)epoch;
            AppendLinuxConsoleLog(bytes, length);
        }, nil);
    ActiveKernariumLinuxRuntime = self;
    [self publish:ONFGuestRuntimeStateLoaded];
    [NSThread detachNewThreadWithBlock:^{ @autoreleasepool {
        NSThread.currentThread.name = @"kernarium-linux-runtime";
        NSError *error = [self runOnWorker];
        self->_runReturned.store(true);
        dispatch_async(self->_controls, ^{
            dispatch_async(dispatch_get_main_queue(), ^{
                if (self->_workerRequiresReopen) KernariumLinuxRequiresReopen = YES;
                [self finish:error];
            });
        });
    }}];
    [self scheduleControlTick];
}

- (NSError *)runOnWorker {
    if (_skipRun.load()) return nil;
    LinuxRuntimeLog("worker entry shape=%u memory=%u processors=%u",
                    (unsigned)_bootShape, _memoryMiB, _processors);
    // The generic Linux framework is selected independently of Andarium's
    // Android-only framework and receives either the legacy Linux overlay
    // request or the API 65 EROFS image + managed data-disk request.
    const int selected = kernarium_runtime_loader_select(KERNARIUM_RUNTIME_GUEST_LINUX);
    LinuxRuntimeLog("loader select=%d", selected);
    if (selected != 0) {
        _workerRequiresReopen = YES;
        return LinuxRuntimeError(5, @"无法加载内置的 Kernarium Linux runtime；请检查 framework 与 API 版本。");
    }
    const kernarium_memory_entitlements entitlements =
        kernarium_runtime_loader_memory_entitlements();
    const kernarium_guest_memory_range range =
        kernarium_runtime_loader_guest_memory_range();
    const uint32_t ceiling = kernarium_runtime_loader_guest_memory_ceiling_mib();
    const unsigned admitted =
        kernarium_runtime_loader_guest_memory_admitted(_memoryMiB);
    ONFKernariumLinuxMemorySnapshot snapshot = {};
    snapshot.available = 1;
    snapshot.requested_guest_mib = _memoryMiB;
    snapshot.guest_memory_admitted = admitted;
    snapshot.guest_memory_ceiling_mib = ceiling;
    snapshot.increased_memory_limit = entitlements.increased_memory_limit;
    snapshot.extended_virtual_addressing = entitlements.extended_virtual_addressing;
    snapshot.physical_memory_bytes = entitlements.physical_memory_bytes;
    LinuxRuntimeLog("memory entitlements increased-limit=%u key=%u "
                    "extended-addressing=%u key=%u known=%u physical=%llu "
                    "limit=%llu max-address=%llu largest-free=%llu",
                    entitlements.increased_memory_limit,
                    entitlements.increased_memory_limit_key,
                    entitlements.extended_virtual_addressing,
                    entitlements.extended_virtual_addressing_key,
                    entitlements.largest_free_address_known,
                    (unsigned long long)entitlements.physical_memory_bytes,
                    (unsigned long long)entitlements.memory_limit_bytes,
                    (unsigned long long)entitlements.max_address_bytes,
                    (unsigned long long)entitlements.largest_free_address_bytes);
    LinuxRuntimeLog("memory plan requested=%u MiB range=%u/%u/%u MiB "
                    "ceiling=%u MiB admitted=%u",
                    _memoryMiB, range.minimum_mib, range.step_mib,
                    range.largest_mib, ceiling, admitted);
    if (!admitted) {
        std::lock_guard<std::mutex> hold(LinuxMemorySnapshotMutex);
        LinuxMemorySnapshot = snapshot;
        return LinuxRuntimeError(6, @"宿主当前可用地址空间不足以启动 Kernarium Linux。");
    }
    const kernarium_launch_memory_set memory =
        kernarium_runtime_loader_launch_memory_set();
    kernarium_runtime_gpu_budget plan = {};
    plan.struct_size = sizeof(plan);
    const int gpuPlanStatus = kernarium_runtime_loader_plan_gpu_budget(
        _memoryMiB, _processors, memory.application_mib, memory.engine_mib,
        memory.headroom_mib, &plan);
    snapshot.gpu_plan_short_of_floor = gpuPlanStatus == 0 && plan.short_of_floor;
    snapshot.process_limit_bytes = plan.process_limit_bytes;
    snapshot.gpu_plan_bytes = plan.budget_bytes;
    snapshot.gpu_plan_available_bytes = plan.available_bytes;
    snapshot.gpu_plan_guest_bytes = plan.guest_memory_bytes;
    snapshot.gpu_plan_engine_bytes = plan.engine_bytes;
    snapshot.gpu_plan_application_bytes = plan.application_bytes;
    snapshot.gpu_plan_headroom_bytes = plan.headroom_bytes;
    {
        std::lock_guard<std::mutex> hold(LinuxMemorySnapshotMutex);
        LinuxMemorySnapshot = snapshot;
    }
    LinuxRuntimeLog("gpu budget plan status=%d launch=%u/%u/%u MiB "
                    "budget=%llu MiB limit=%llu MiB available=%llu MiB "
                    "guest=%llu MiB engine=%llu MiB app=%llu MiB headroom=%llu MiB "
                    "short=%u",
                    gpuPlanStatus, memory.application_mib, memory.engine_mib,
                    memory.headroom_mib,
                    (unsigned long long)(plan.budget_bytes >> 20),
                    (unsigned long long)(plan.process_limit_bytes >> 20),
                    (unsigned long long)(plan.available_bytes >> 20),
                    (unsigned long long)(plan.guest_memory_bytes >> 20),
                    (unsigned long long)(plan.engine_bytes >> 20),
                    (unsigned long long)(plan.application_bytes >> 20),
                    (unsigned long long)(plan.headroom_bytes >> 20),
                    plan.short_of_floor);
    if (gpuPlanStatus != 0) {
        return LinuxRuntimeError(7, @"宿主可用内存不足以同时容纳 Kernarium Linux 与 GPU。");
    }
    if (plan.short_of_floor) {
        LinuxRuntimeLog("gpu budget below the 352 MiB safety floor; "
                        "continuing because Kernarium/iDroid upstream does");
    }
    if (_skipRun.load()) return nil;

#if TARGET_OS_SIMULATOR
    const BOOL requiresJIT = NO;
#else
    const BOOL requiresJIT = YES;
#endif
    if (requiresJIT) {
        LinuxRuntimeLog("jit prepare enter memory=%u processors=%u",
                        _memoryMiB, _processors);
        const int jitStatus = kernarium_runtime_loader_prepare_jit(
            1, _memoryMiB, _processors);
        const int jitMatches = jitStatus == KERNARIUM_RUNTIME_JIT_READY
            ? kernarium_runtime_loader_jit_matches_prepared(_memoryMiB, _processors)
            : 0;
        LinuxRuntimeLog("jit prepare returned status=%d matches=%d", jitStatus, jitMatches);
        if (jitStatus != KERNARIUM_RUNTIME_JIT_READY || !jitMatches) {
            _jitReady.store(false);
            NSString *message = [NSString stringWithFormat:
                @"Kernarium Linux JIT 准备失败（status=%d, matches=%d）；未启动客体，未回退 Gadgets。",
                jitStatus, jitMatches];
            return LinuxRuntimeError(24, message);
        }
        _jitReady.store(true);
    } else {
        LinuxRuntimeLog("jit prepare skipped on simulator; using gadgets");
        _jitReady.store(false);
    }

    _panelConnectorStop.store(false);
    _panelConnected.store(false);
    _provisioningStop.store(false);
    _panelFrameReceived.store(false);
    std::thread([self] { [self connectPanelLoop]; }).detach();
    if (_bootShape == ONFKernariumLinuxBootShapeImageDisk) {
        std::thread([self] { [self provisioningLoop]; }).detach();
    }

    kernarium_runtime_boot request = {};
    request.struct_size = sizeof(request);
    request.width = (uint32_t)std::lround(_displaySize.width);
    request.height = (uint32_t)std::lround(_displaySize.height);
    request.dots_per_inch = _dpi;
    request.guest_memory_mib = _memoryMiB;
    request.guest_processor_count = _processors;
    if (_bootShape == ONFKernariumLinuxBootShapeImageDisk) {
        const char *imagePath = _image.fileSystemRepresentation;
        const char *initPath = _imageInit.fileSystemRepresentation;
        const char *dataDiskPath = _dataDisk.fileSystemRepresentation;
        if (!imagePath || !dataDiskPath) {
            _jitReady.store(false);
            return LinuxRuntimeError(23, @"Kernarium Linux EROFS 或数据盘路径不可读。");
        }
        request.image_path = imagePath;
        request.image_init = _imageInit ? initPath : nullptr;
        request.data_disk_path = dataDiskPath;
        request.data_gib = _dataGiB;
        request.data_layout = _dataLayout;
        LinuxRuntimeLog("boot request shape=image-disk image=%s init=%s "
                        "data=%s data-gib=%u layout=%u",
                        imagePath, request.image_init ?: "(none)", dataDiskPath,
                        _dataGiB, _dataLayout);
    } else {
        const char *rootfsPath = _rootfs.fileSystemRepresentation;
        const char *overlayPath = _overlay.fileSystemRepresentation;
        if (!rootfsPath || !overlayPath) {
            _jitReady.store(false);
            return LinuxRuntimeError(7, @"Kernarium Linux rootfs 或 overlay 路径不可读。");
        }
        request.rootfs_path = rootfsPath;
        request.overlay_path = overlayPath;
        LinuxRuntimeLog("boot request shape=legacy-overlay rootfs=%s overlay=%s",
                        rootfsPath, overlayPath);
    }
    request.gpu_budget_application_mib = memory.application_mib;
    request.gpu_budget_engine_mib = memory.engine_mib;
    request.gpu_budget_headroom_mib = memory.headroom_mib;
    request.use_jit = requiresJIT
        ? KERNARIUM_RUNTIME_ENGINE_JIT
        : KERNARIUM_RUNTIME_ENGINE_GADGETS;
    LinuxRuntimeLog("engine selected=%s",
                    requiresJIT ? "jit" : "gadgets");
    LinuxRuntimeLog("loader run enter display=%.0fx%.0f dpi=%u",
                    _displaySize.width, _displaySize.height, _dpi);
    const int status = kernarium_runtime_loader_run(_display, &request);
    LinuxRuntimeLog("loader run returned status=%d", status);
    _jitReady.store(false);
    {
        std::lock_guard<std::mutex> hold(LinuxMemorySnapshotMutex);
        LinuxMemorySnapshot.runtime_running = 0;
        LinuxMemorySnapshot.live_statistics_available = 0;
        LinuxMemorySnapshot.guest_memory_bytes = 0;
        LinuxMemorySnapshot.guest_memory_held_bytes = 0;
        LinuxMemorySnapshot.gpu_memory_budget_bytes = 0;
        LinuxMemorySnapshot.gpu_memory_used_bytes = 0;
        LinuxMemorySnapshot.gpu_memory_refusals = 0;
    }
    _workerRequiresReopen = status != 0;
    return status == 0 ? nil : LinuxRuntimeError(status,
        [NSString stringWithFormat:@"Kernarium Linux runtime exited (%d); guest shutdown was not confirmed.", status]);
}

- (void)connectPanelLoop {
    NSThread.currentThread.name = @"ikernel-panel-vsock";
    while (!_panelConnectorStop.load() && !_runReturned.load()) {
        IKernelPanelBridge *existing = nil;
        {
            std::lock_guard<std::mutex> hold(_panelMutex);
            existing = _panelBridge;
        }
        if (existing) {
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
            continue;
        }
        int descriptor = kernarium_runtime_loader_connect_vsock(27042, 250);
        if (descriptor < 0) {
            std::this_thread::sleep_for(std::chrono::milliseconds(250));
            continue;
        }
        __block NSError *error = nil;
        __block BOOL accepted = NO;
        dispatch_sync(dispatch_get_main_queue(), ^{
            if (self->_panelConnectorStop.load() || self->_runReturned.load() ||
                !self->_display.window) {
                close(descriptor);
                return;
            }
            IKernelPanelBridge *panel = [[IKernelPanelBridge alloc]
                initWithConnectedSocket:descriptor error:&error];
            if (!panel) {
                close(descriptor);
                return;
            }
            __weak typeof(self) weakSelf = self;
            __weak IKernelPanelBridge *weakPanel = panel;
            panel.frameReceived = ^(uint32_t width, uint32_t height, uint32_t sequence) {
                (void)width; (void)height; (void)sequence;
                ONFKernariumLinuxRuntime *strongSelf = weakSelf;
                IKernelPanelBridge *activePanel = weakPanel;
                if (strongSelf && activePanel) {
                    BOOL current = NO;
                    {
                        std::lock_guard<std::mutex> hold(strongSelf->_panelMutex);
                        current = strongSelf->_panelBridge == activePanel;
                    }
                    if (current) {
                        strongSelf->_panelFrameReceived.store(true);
                        if (strongSelf->_bootShape == ONFKernariumLinuxBootShapeImageDisk)
                            strongSelf->_ready = YES;
                    }
                }
            };
            panel.connectionChanged = ^(BOOL connected, NSError *panelError) {
                ONFKernariumLinuxRuntime *strongSelf = weakSelf;
                IKernelPanelBridge *endedPanel = weakPanel;
                if (!strongSelf) return;
                if (!connected) {
                    BOOL wasCurrent = NO;
                    {
                        std::lock_guard<std::mutex> hold(strongSelf->_panelMutex);
                        if (strongSelf->_panelBridge == endedPanel) {
                            strongSelf->_panelBridge = nil;
                            wasCurrent = YES;
                        }
                    }
                    if (!wasCurrent) return;
                    strongSelf->_panelConnected.store(false);
                    strongSelf->_panelFrameReceived.store(false);
                    if (strongSelf->_bootShape == ONFKernariumLinuxBootShapeImageDisk)
                        strongSelf->_ready = NO;
                    [strongSelf cancelAllTouches];
                    if (panelError)
                        LinuxRuntimeLog("panel vsock ended error=%s",
                                        panelError.localizedDescription.UTF8String ?: "unknown");
                    if (strongSelf->_panelView == endedPanel.displayView) {
                        [strongSelf->_panelView removeFromSuperview];
                        strongSelf->_panelView = nil;
                    }
                }
            };
            {
                std::lock_guard<std::mutex> hold(self->_panelMutex);
                if (self->_panelConnectorStop.load() || self->_runReturned.load()) {
                    [panel stop];
                    return;
                }
                self->_panelBridge = panel;
            }
            UIView *view = panel.displayView;
            view.userInteractionEnabled = NO;
            view.accessibilityElementsHidden = YES;
            view.frame = self->_display.bounds;
            view.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
            [self->_display addSubview:view];
            self->_panelView = view;
            self->_panelFrameReceived.store(false);
            self->_panelConnected.store(true);
            [panel start];
            accepted = YES;
        });
        if (!accepted) {
            if (error)
                LinuxRuntimeLog("panel vsock setup failed error=%s",
                                error.localizedDescription.UTF8String ?: "unknown");
            std::this_thread::sleep_for(std::chrono::milliseconds(500));
        }
    }
}

- (void)provisioningLoop {
    @autoreleasepool {
        NSThread.currentThread.name = @"kernarium-apple-input-vsock";
        const uint64_t total = PinnedAppleInputTotalBytes();
        NSArray<NSDictionary *> *appleInputs = _appleInputs;
        int descriptor = -1;
        if (appleInputs.count != 3) {
            [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseWaitingForGuest
                message:@"数据盘已准备，跳过 8.25 GB Apple 输入复核，正在等待 ikernel 面板…"
                done:0 total:total];
            while (!_panelConnectorStop.load() && !_runReturned.load() &&
                   !_provisioningStop.load()) {
                if (_panelConnected.load()) {
                    if (!ONFKernariumLinuxDataDiskMarkPrepared(_dataDisk, _dataGiB))
                        LinuxRuntimeLog("prepared receipt persist failed");
                    [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseAlreadyPrepared
                        message:@"数据盘已处于 prepared 状态，继续启动 ikernel 面板。"
                        done:total total:total];
                    return;
                }
                descriptor = kernarium_runtime_loader_connect_vsock(
                    ProvisioningUploadPort, 250);
                if (descriptor >= 0) {
                    ForgetPreparedDataDisk(_dataDisk);
                    [self reportProvisioningPhase:
                        ONFKernariumLinuxProvisioningPhaseNeedsCacheRepairInputs
                        message:@"客体请求重新准备 Apple 输入；正在校验本地输入并继续启动…"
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
                            repairError = LinuxRuntimeError(
                                ENOTSUP, @"宿主不支持缓存恢复输入复用。");
                            dispatch_semaphore_signal(replySignal);
                        }
                    });
                    BOOL replyReceived = NO;
                    while (!_panelConnectorStop.load() && !_runReturned.load() &&
                           !_provisioningStop.load()) {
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
                        if (!_panelConnectorStop.load() && !_runReturned.load() &&
                            !_provisioningStop.load()) {
                            [self reportProvisioningPhase:
                                ONFKernariumLinuxProvisioningPhaseFailed
                                message:repairError.localizedDescription ?:
                                    @"无法恢复已准备数据盘的 Apple 输入。"
                                done:0 total:total];
                        }
                        return;
                    }
                    appleInputs = repairInputs;
                    break;
                }
                std::this_thread::sleep_for(std::chrono::milliseconds(75));
            }
            if (descriptor < 0) return;
        }
        [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseVerifying
                              message:@"正在复核三个 Apple 输入文件（8.25 GB）…"
                                 done:0 total:total];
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
                !pinnedComponent || !pinnedFile || !pinnedManifestDigest ||
                ![component isEqual:pinnedComponent] ||
                ![file isEqual:pinnedFile] ||
                !bytes || bytes.unsignedLongLongValue != pinned.bytes ||
                ![manifestDigestHex isEqual:pinnedManifestDigest] ||
                !DecodeHexDigest(manifestDigestHex, manifestDigest) ||
                !transferDigestHex ||
                !DecodeHexDigest(transferDigestHex, transferDigest) ||
                (pinned.aea
                    ? [transferDigestHex isEqual:manifestDigestHex]
                    : ![transferDigestHex isEqual:manifestDigestHex]) ||
                lstat(url.fileSystemRepresentation, &attributes) != 0 ||
                !S_ISREG(attributes.st_mode) ||
                attributes.st_size != (off_t)pinned.bytes ||
                access(url.fileSystemRepresentation, R_OK) != 0) {
                if (descriptor >= 0) {
                    close(descriptor);
                    descriptor = -1;
                }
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
                @"transferDigest":
                    [NSData dataWithBytes:transferDigest length:sizeof(transferDigest)],
            }];
        }

        [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseWaitingForGuest
                              message:@"等待 Linux 客体在 27043 端口接收 Apple 输入…"
                                 done:0 total:total];
        if (descriptor < 0) {
            while (!_panelConnectorStop.load() && !_runReturned.load() &&
                   !_provisioningStop.load()) {
                if (_panelConnected.load()) {
                    if (!ONFKernariumLinuxDataDiskMarkPrepared(_dataDisk, _dataGiB))
                        LinuxRuntimeLog("prepared receipt persist failed");
                    [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseAlreadyPrepared
                        message:@"数据盘已处于 prepared 状态，继续启动 ikernel 面板。"
                        done:total total:total];
                    return;
                }
                descriptor = kernarium_runtime_loader_connect_vsock(
                    ProvisioningUploadPort, 250);
                if (descriptor >= 0) break;
                std::this_thread::sleep_for(std::chrono::milliseconds(75));
            }
        }
        if (descriptor < 0) return;

        int noSignal = 1;
#ifdef SO_NOSIGPIPE
        (void)setsockopt(descriptor, SOL_SOCKET, SO_NOSIGPIPE,
                         &noSignal, sizeof(noSignal));
#else
        (void)noSignal;
#endif
        if (!SetSocketNonBlocking(descriptor)) {
            const int code = errno;
            close(descriptor);
            if (!_panelConnectorStop.load() && !_runReturned.load() &&
                !_provisioningStop.load()) {
                [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseFailed
                    message:[NSString stringWithFormat:@"无法配置 Apple 输入 vsock：%s。",
                             strerror(code)]
                    done:0 total:total];
            }
            return;
        }

        BOOL (^transportCanceled)(void) = ^BOOL {
            return self->_panelConnectorStop.load() ||
                   self->_runReturned.load() ||
                   self->_provisioningStop.load();
        };
        [self reportProvisioningPhase:ONFKernariumLinuxProvisioningPhaseTransferring
                              message:@"正在通过 vsock 传输三个 Apple 原始组件…"
                                 done:0 total:total];
        uint64_t sent = 0;
        const auto started = std::chrono::steady_clock::now();
        auto lastReport = started;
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
                                          transportCanceled, &transportError)) {
                break;
            }

            const int source = open(url.fileSystemRepresentation,
                                    O_RDONLY | O_CLOEXEC);
            struct stat attributes = {};
            if (source < 0 || fstat(source, &attributes) != 0 ||
                !S_ISREG(attributes.st_mode) ||
                attributes.st_size != (off_t)expected) {
                const int code = errno;
                if (source >= 0) close(source);
                transportError = LinuxRuntimeError(code ?: EIO,
                    [NSString stringWithFormat:@"Apple 输入 %@ 在传输前发生变化。", file]);
                break;
            }
            constexpr size_t chunkBytes = 4 * 1024 * 1024;
            uint8_t *buffer = (uint8_t *)malloc(chunkBytes);
            if (!buffer) {
                close(source);
                transportError = LinuxRuntimeError(ENOMEM, @"无法分配 Apple 输入传输缓冲区。");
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
                        transportError = LinuxRuntimeError(errno ?: EIO,
                            [NSString stringWithFormat:@"读取 Apple 输入 %@ 失败。", file]);
                        failed = YES;
                        break;
                    }
                    received += (size_t)count;
                }
                if (failed ||
                    !WriteAllWithCancellation(descriptor, buffer, received,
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
            message:@"三个 Apple 输入已传完；客体正在校验、解包并准备持久数据盘（首次准备占用数十 GiB，实际首次准备峰值待真机测量）…"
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
                message:@"客体返回了无效的 KFPACK01 完成记录。"
                done:total total:total];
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
            LinuxRuntimeLog("prepared receipt persist failed");
    }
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
            const BOOL statisticsAvailable =
                kernarium_runtime_loader_read_statistics(&stats) == 0;
            const BOOL executing = statisticsAvailable && stats.processor_count != 0;
            {
                std::lock_guard<std::mutex> hold(LinuxMemorySnapshotMutex);
                if (LinuxMemorySnapshot.available) {
                    LinuxMemorySnapshot.runtime_running = executing;
                    LinuxMemorySnapshot.live_statistics_available = statisticsAvailable;
                    LinuxMemorySnapshot.guest_memory_bytes = statisticsAvailable
                        ? stats.memory_bytes : 0;
                    LinuxMemorySnapshot.guest_memory_held_bytes = statisticsAvailable
                        ? stats.memory_held_bytes : 0;
                    LinuxMemorySnapshot.gpu_memory_budget_bytes = statisticsAvailable
                        ? stats.gpu_memory_budget_bytes : 0;
                    LinuxMemorySnapshot.gpu_memory_used_bytes = statisticsAvailable
                        ? stats.gpu_memory_used_bytes : 0;
                    LinuxMemorySnapshot.gpu_memory_refusals = statisticsAvailable
                        ? stats.gpu_memory_refusals : 0;
                }
            }
            if (stopping) {
                if (executing && !self->_attemptedStopSync) {
                    kernarium_runtime_settle settle = {};
                    settle.struct_size = sizeof(settle);
                    const int dirty = kernarium_runtime_loader_sync(&settle);
                    self->_attemptedStopSync = settle.guest_storage != KERNARIUM_RUNTIME_GUEST_STORAGE_NO_GUEST &&
                                               settle.guest_storage != KERNARIUM_RUNTIME_GUEST_STORAGE_NOT_REPORTED;
                    if (dirty != 0 || settle.guest_storage != KERNARIUM_RUNTIME_GUEST_STORAGE_CONFIRMED)
                        NSLog(@"Kernarium Linux overlay writeback not confirmed (host=%d guest=%u)",
                              dirty, settle.guest_storage);
                }
                if (!self->_runReturned.load()) kernarium_runtime_loader_request_stop();
            }
            dispatch_async(dispatch_get_main_queue(), ^{
                if (![self live]) return;
                if (self->_bootShape == ONFKernariumLinuxBootShapeImageDisk) {
                    const BOOL panelReady =
                        self->_panelConnected.load() && self->_panelFrameReceived.load() &&
                        !self->_stopRequested;
                    if (!panelReady && self->_ready) {
                        self->_ready = NO;
                        [self cancelAllTouches];
                    } else if (panelReady) {
                        self->_ready = YES;
                        [self publish:ONFGuestRuntimeStateRunning];
                    }
                    [self scheduleControlTick];
                    return;
                }
                if (executing && !self->_stopRequested) {
                    const BOOL restarted = stats.boot_index != self->_bootIndex;
                    if (restarted || stats.display_active != 1) {
                        self->_bootIndex = stats.boot_index;
                        self->_ready = NO;
                        [self cancelAllTouches];
                    }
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
        IKernelPanelBridge *panel = nil;
        {
            std::lock_guard<std::mutex> hold(_panelMutex);
            panel = _panelBridge;
        }
        if (panel) {
            (void)[panel sendTouchSlot:slot phase:IKernelPanelTouchPhaseCancel x:0 y:0];
        }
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
        std::lock_guard<std::mutex> hold(_panelMutex);
        panel = _panelBridge;
    }
    if (!panel || ![panel sendTouchSlot:slot phase:(IKernelPanelTouchPhase)action x:x y:y]) {
        if (action == ONFGuestTouchActionBegin || action == ONFGuestTouchActionEnd) _contacts &= ~bit;
        return NO;
    }
    if (action == ONFGuestTouchActionEnd) _contacts &= ~bit;
    return YES;
}

- (void)cancelAllTouches {
    for (unsigned slot = 0; _contacts && slot < KERNARIUM_RUNTIME_TOUCH_CONTACTS; ++slot)
        [self touchSlot:slot action:ONFGuestTouchActionCancel normalizedX:0 normalizedY:0];
}

- (BOOL)tabletAction:(ONFGuestTabletAction)action normalizedX:(double)x normalizedY:(double)y { return NO; }
- (BOOL)home { return NO; }
- (BOOL)pause {
    if (![self isRunning] || _stopRequested || _pauseRequested) return NO;
    [self cancelAllTouches];
    _pauseRequested = YES;
    dispatch_async(_controls, ^{
        if (self->_runReturned.load()) return;
        kernarium_runtime_settle settle = {};
        settle.struct_size = sizeof(settle);
        const int dirty = kernarium_runtime_loader_quiesce_resident(&settle);
        if (dirty != 0 || settle.guest_suspension != KERNARIUM_RUNTIME_GUEST_SUSPENSION_SUSPENDED)
            NSLog(@"Kernarium Linux suspension not confirmed (host=%d guest=%u)", dirty, settle.guest_suspension);
    });
    return YES;
}

- (BOOL)resume {
    if (![self live] || _stopRequested || !_pauseRequested) return NO;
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
    if (![self live] || _stopRequested) return NO;
    [self cancelAllTouches];
    _stopRequested = YES;
    _skipRun.store(true);
    return YES;
}
@end

extern "C" BOOL ONFKernariumLinuxDataDiskIsPrepared(
    NSURL *dataDiskURL, uint32_t dataGiB) {
    if (!dataDiskURL.isFileURL || !dataDiskURL.path.isAbsolutePath ||
        dataGiB == 0 || dataGiB > 2048) return NO;
    const uint64_t expectedBytes = (uint64_t)dataGiB << 30;
    struct stat attributes = {};
    if (lstat(dataDiskURL.fileSystemRepresentation, &attributes) != 0 ||
        !S_ISREG(attributes.st_mode) ||
        attributes.st_size != (off_t)expectedBytes) return NO;
    NSString *guid = PreparedDataDiskGUID(dataDiskURL);
    if (!guid) return NO;
    NSDictionary *receipts = ReadPreparedDataDiskReceipts();
    id record = receipts[guid];
    if (![record isKindOfClass:NSDictionary.class] ||
        ![record[@"schema"] isEqual:@1] ||
        ![record[@"diskGUID"] isEqual:guid] ||
        ![record[@"deviceKey"] isEqual:@"iPhone11,8-22H401"] ||
        ![record[@"dataDiskGiB"] isKindOfClass:NSNumber.class] ||
        [record[@"dataDiskGiB"] unsignedIntValue] != dataGiB ||
        ![record[@"dataDiskBytes"] isKindOfClass:NSNumber.class] ||
        [record[@"dataDiskBytes"] unsignedLongLongValue] != expectedBytes) return NO;
    return YES;
}

extern "C" BOOL ONFKernariumLinuxDataDiskMarkPrepared(
    NSURL *dataDiskURL, uint32_t dataGiB) {
    if (!dataDiskURL.isFileURL || !dataDiskURL.path.isAbsolutePath ||
        dataGiB == 0 || dataGiB > 2048) return NO;
    const uint64_t expectedBytes = (uint64_t)dataGiB << 30;
    struct stat attributes = {};
    if (lstat(dataDiskURL.fileSystemRepresentation, &attributes) != 0 ||
        !S_ISREG(attributes.st_mode) ||
        attributes.st_size != (off_t)expectedBytes) return NO;
    NSString *guid = PreparedDataDiskReceiptKey(dataDiskURL, dataGiB);
    if (!guid) return NO;
    NSMutableDictionary *receipts = [ReadPreparedDataDiskReceipts() mutableCopy];
    receipts[guid] = @{
        @"schema": @1,
        @"diskGUID": guid,
        @"dataDiskGiB": @(dataGiB),
        @"dataDiskBytes": @(expectedBytes),
        @"deviceKey": @"iPhone11,8-22H401",
    };
    return WritePreparedDataDiskReceipts(receipts.copy);
}

extern "C" id<ONFGuestRuntimeBackend> ONFMakeKernariumLinuxRuntime(
    ONFKernariumLinuxRuntimeConfiguration configuration, NSError **error) {
    NSError *problem = nil;
    const ONFKernariumLinuxBootShape shape = configuration.bootShape;
    const BOOL imageDisk = shape == ONFKernariumLinuxBootShapeImageDisk;
    NSURL *rootfs = configuration.rootfsURL;
    NSURL *overlay = configuration.overlayURL;
    NSURL *image = configuration.imageURL;
    NSString *imageInit = configuration.imageInitPath;
    NSURL *dataDisk = configuration.dataDiskURL;
    NSArray<NSDictionary *> *appleInputs = configuration.appleInputs;
    if (!NSThread.isMainThread) {
        problem = LinuxRuntimeError(8, @"Kernarium Linux 验证实例必须在主线程创建。");
    } else if (!imageDisk && shape != ONFKernariumLinuxBootShapeLegacyOverlay) {
        problem = LinuxRuntimeError(9, @"Kernarium Linux 启动形状无效。");
    } else if (!imageDisk &&
               (!rootfs || !overlay || !ValidateLinuxPaths(rootfs, overlay, &problem))) {
        if (!problem) problem = LinuxRuntimeError(9, @"rootfs 和 overlay 路径都必须提供。");
    } else if (imageDisk &&
               (!image || !dataDisk ||
                !ValidateImageDiskPaths(image, imageInit, dataDisk,
                                        configuration.dataDiskGiB,
                                        configuration.dataLayout, &problem))) {
        if (!problem) problem = LinuxRuntimeError(9, @"EROFS 与数据盘路径都必须提供。");
    } else if (imageDisk &&
               !(([appleInputs isKindOfClass:NSArray.class] && appleInputs.count == 3) ||
                 ((appleInputs == nil ||
                   ([appleInputs isKindOfClass:NSArray.class] && appleInputs.count == 0)) &&
                  ONFKernariumLinuxDataDiskIsPrepared(dataDisk, configuration.dataDiskGiB)))) {
        problem = LinuxRuntimeError(22,
            @"Kernarium Linux 首次准备需要恰好三个已校验的 Apple 输入文件；仅已准备数据盘可直接启动。");
    } else if (configuration.guestMemoryMiB < 512 || configuration.guestMemoryMiB > 8192 ||
               configuration.guestProcessorCount == 0 || configuration.guestProcessorCount > 8 ||
               configuration.displayWidth < 320 || configuration.displayWidth > 4096 ||
               configuration.displayHeight < 320 || configuration.displayHeight > 4096 ||
               configuration.dotsPerInch < 72 || configuration.dotsPerInch > 640) {
        problem = LinuxRuntimeError(10, @"Kernarium Linux 内存、CPU 或显示参数超出支持范围。");
    } else {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (!device) {
            problem = LinuxRuntimeError(11, @"当前宿主没有可用的 Metal 设备，无法创建 Kernarium 显示层。");
        } else {
            return [[ONFKernariumLinuxRuntime alloc]
                initWithDevice:device bootShape:shape rootfs:rootfs overlay:overlay
                image:image imageInit:imageInit dataDisk:dataDisk
                dataGiB:configuration.dataDiskGiB dataLayout:configuration.dataLayout
                appleInputs:appleInputs
                provisioningObserver:configuration.provisioningObserver
                size:CGSizeMake(configuration.displayWidth, configuration.displayHeight)
                dpi:configuration.dotsPerInch memory:configuration.guestMemoryMiB
                processors:configuration.guestProcessorCount];
        }
    }
    if (error) *error = problem;
    return nil;
}
