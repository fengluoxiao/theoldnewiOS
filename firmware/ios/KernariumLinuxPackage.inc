// GPL-2.0-or-later. Validate external format-4 Kernarium Linux packages.
#import <CommonCrypto/CommonDigest.h>
#import <errno.h>
#import <fcntl.h>
#import <limits.h>
#import <stdint.h>
#import <string.h>
#import <sys/stat.h>
#import <unistd.h>

static NSString *const ONFKernariumLinuxSignaturePolicy = @"skipped-idroid-parity";
static NSString *const ONFKernariumLinuxCompactPackageMode = @"compact-image-boot";
static NSString *const ONFKernariumLinuxBackend = @"kernarium-linux-ikernel";
static NSString *const ONFKernariumLinuxIDroidmonyBackend = @"idroidmony-jit-ikernel";
static NSString *const ONFKernariumLinuxIDroidmonyRuntime = @"idroidmony-jit";
static NSString *const ONFKernariumLinuxKernariumRuntime = @"kernarium";
static const unsigned long long ONFKernariumLinuxMinimumRootfsBytes = 512ULL << 20;
static const unsigned long long ONFKernariumLinuxMaximumRootfsBytes = 64ULL << 30;
static const unsigned long long ONFKernariumLinuxCompactMinimumRootfsBytes = 32ULL << 20;
static const unsigned long long ONFKernariumLinuxCompactMaximumRootfsBytes = 128ULL << 20;
static const unsigned long long ONFKernariumLinuxMaximumGuestInputBytes = 512ULL << 20;
static const unsigned long long ONFKernariumLinuxCompactRootfsAlignment = 16ULL << 20;
static const unsigned long long ONFKernariumLinuxOverlayGiB = 1ULL << 30;
static const long long ONFKernariumLinuxCompactOverlayGiB = 48;
static const long long ONFKernariumLinuxCompactDataLayout = 2;
static const long long ONFKernariumLinuxImageBootAPIVersion = 65;

static NSError *ONFKernariumLinuxPOSIXFailure(NSString *prefix, int code) {
    const char *detail = strerror(code);
    return Failure([NSString stringWithFormat:@"%@（%s，errno %d）",
                    prefix, detail ?: "unknown", code]);
}

static BOOL ONFKernariumLinuxUsableUBDPath(NSString *path) {
    if (![path isKindOfClass:NSString.class] || !path.length) return NO;
    const unsigned char *bytes = (const unsigned char *)path.fileSystemRepresentation;
    if (!bytes || !*bytes) return NO;
    for (; *bytes; ++bytes) {
        switch (*bytes) {
        case ' ': case '\t': case '\n': case '\v': case '\f': case '\r':
        case 0xA0: case '"': case ',': case ':':
            return NO;
        default:
            break;
        }
    }
    return YES;
}

static BOOL ONFKernariumLinuxSafeRelativePath(id value) {
    if (![value isKindOfClass:NSString.class] || ![(NSString *)value length]) return NO;
    NSString *path = value;
    if ([path hasPrefix:@"/"] || [path containsString:@","] || [path containsString:@":"]) return NO;
    if ([path rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) return NO;
    for (NSString *part in path.pathComponents) {
        if (!part.length || [part isEqual:@"."] || [part isEqual:@".."] || [part isEqual:@"/"]) return NO;
    }
    return YES;
}

static BOOL ONFKernariumLinuxReadBoolean(id value, BOOL *result) {
    if (![value isKindOfClass:NSNumber.class] ||
        CFGetTypeID((__bridge CFTypeRef)value) != CFBooleanGetTypeID()) return NO;
    if (result) *result = [value boolValue];
    return YES;
}

static NSURL *ONFKernariumLinuxResolvePath(NSURL *folder, id relative, BOOL requireFile,
                                           NSError **error) {
    if (!folder.isFileURL || !ONFKernariumLinuxSafeRelativePath(relative)) {
        if (error) *error = Failure(@"format 4 清单中的文件路径无效");
        return nil;
    }
    NSFileManager *files = NSFileManager.defaultManager;
    NSArray<NSString *> *parts = [(NSString *)relative pathComponents];
    NSURL *current = folder;
    for (NSUInteger index = 0; index < parts.count; ++index) {
        current = [current URLByAppendingPathComponent:parts[index]];
        NSError *problem = nil;
        NSDictionary *attributes = [files attributesOfItemAtPath:current.path error:&problem];
        if (!attributes) {
            if (!requireFile && index + 1 == parts.count &&
                ![[NSFileManager defaultManager] fileExistsAtPath:current.path]) {
                return current;
            }
            if (error) *error = problem ?: Failure([NSString stringWithFormat:@"format 4 清单文件不存在：%@",
                                                    relative]);
            return nil;
        }
        if ([attributes[NSFileType] isEqual:NSFileTypeSymbolicLink]) {
            if (error) *error = Failure(@"format 4 固件不能包含符号链接");
            return nil;
        }
        const BOOL last = index + 1 == parts.count;
        if (!last && ![attributes[NSFileType] isEqual:NSFileTypeDirectory]) {
            if (error) *error = Failure(@"format 4 固件目录结构不正确");
            return nil;
        }
        if (last && requireFile && ![attributes[NSFileType] isEqual:NSFileTypeRegular]) {
            if (error) *error = Failure(@"format 4 固件组件必须是普通文件");
            return nil;
        }
    }
    return current;
}

static BOOL ONFKernariumLinuxIsSHA256(id value) {
    if (![value isKindOfClass:NSString.class] || [(NSString *)value length] != 64) return NO;
    NSCharacterSet *hex = [NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdef"];
    return [[(NSString *)value lowercaseString] rangeOfCharacterFromSet:hex.invertedSet].location == NSNotFound;
}

static NSString *ONFKernariumLinuxFileSHA256Labeled(NSURL *url, NSString *label,
                                                     NSError **error) {
    int descriptor = open(url.fileSystemRepresentation, O_RDONLY | O_CLOEXEC);
    if (descriptor < 0) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(
            [NSString stringWithFormat:@"无法读取 %@", label], errno);
        return nil;
    }
    CC_SHA256_CTX context;
    CC_SHA256_Init(&context);
    uint8_t *buffer = malloc(1024 * 1024);
    if (!buffer) {
        close(descriptor);
        if (error) *error = Failure(
            [NSString stringWithFormat:@"无法分配 %@ 校验缓冲区", label]);
        return nil;
    }
    for (;;) {
        ssize_t count = read(descriptor, buffer, 1024 * 1024);
        if (count < 0 && errno == EINTR) continue;
        if (count < 0) {
            const int code = errno;
            free(buffer);
            close(descriptor);
            if (error) *error = ONFKernariumLinuxPOSIXFailure(
                [NSString stringWithFormat:@"读取 %@ 失败", label], code);
            return nil;
        }
        if (count == 0) break;
        CC_SHA256_Update(&context, buffer, (CC_LONG)count);
    }
    const int closeStatus = close(descriptor);
    const int closeCode = errno;
    free(buffer);
    if (closeStatus != 0) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(
            [NSString stringWithFormat:@"关闭 %@ 失败", label], closeCode);
        return nil;
    }
    uint8_t digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256_Final(digest, &context);
    NSMutableString *result = [NSMutableString stringWithCapacity:64];
    for (unsigned index = 0; index < sizeof(digest); ++index)
        [result appendFormat:@"%02x", digest[index]];
    return result;
}

static NSString *ONFKernariumLinuxFileSHA256(NSURL *url, NSError **error) {
    return ONFKernariumLinuxFileSHA256Labeled(url, @"Linux rootfs", error);
}

static BOOL ONFKernariumLinuxIsExt4(NSURL *url, NSError **error) {
    int descriptor = open(url.fileSystemRepresentation, O_RDONLY | O_CLOEXEC);
    if (descriptor < 0) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(@"Linux rootfs 无法打开", errno);
        return NO;
    }
    uint8_t magic[2] = {};
    ssize_t count;
    do {
        count = pread(descriptor, magic, sizeof(magic), 1080);
    } while (count < 0 && errno == EINTR);
    const int readCode = errno;
    if (close(descriptor) != 0 && count == (ssize_t)sizeof(magic)) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(@"关闭 Linux rootfs 失败", errno);
        return NO;
    }
    if (count < 0) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(@"读取 Linux rootfs superblock 失败", readCode);
        return NO;
    }
    if (count != (ssize_t)sizeof(magic) || magic[0] != 0x53 || magic[1] != 0xEF) {
        if (error) *error = Failure(@"Linux rootfs 不是 ext4 文件系统镜像");
        return NO;
    }
    return YES;
}

static BOOL ONFKernariumLinuxIsEROFS(NSURL *url, NSError **error) {
    int descriptor = open(url.fileSystemRepresentation, O_RDONLY | O_CLOEXEC);
    if (descriptor < 0) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(@"Linux EROFS rootfs 无法打开", errno);
        return NO;
    }
    uint8_t magic[4] = {};
    ssize_t count;
    do {
        count = pread(descriptor, magic, sizeof(magic), 1024);
    } while (count < 0 && errno == EINTR);
    const int readCode = errno;
    if (close(descriptor) != 0 && count == (ssize_t)sizeof(magic)) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(@"关闭 Linux EROFS rootfs 失败", errno);
        return NO;
    }
    if (count < 0) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(@"读取 Linux EROFS superblock 失败", readCode);
        return NO;
    }
    /* EROFS_SUPER_MAGIC_V1 (0xE0F5E1E2), stored little-endian at offset 1024. */
    if (count != (ssize_t)sizeof(magic) || magic[0] != 0xE2 || magic[1] != 0xE1 ||
        magic[2] != 0xF5 || magic[3] != 0xE0) {
        if (error) *error = Failure(@"Linux rootfs 不是 EROFS 文件系统镜像");
        return NO;
    }
    return YES;
}

static BOOL ONFKernariumLinuxSameFile(NSURL *firstURL, NSURL *secondURL) {
    struct stat first = {};
    struct stat second = {};
    if (lstat(firstURL.fileSystemRepresentation, &first) != 0 ||
        lstat(secondURL.fileSystemRepresentation, &second) != 0) return NO;
    return first.st_dev == second.st_dev && first.st_ino == second.st_ino;
}

static NSString *ONFKernariumLinuxVerifiedGuestInput(NSURL *url,
                                                     NSNumber *expectedBytes,
                                                     NSString *label,
                                                     NSError **error) {
    struct stat before = {};
    if (lstat(url.fileSystemRepresentation, &before) != 0 ||
        !S_ISREG(before.st_mode) ||
        before.st_size != (off_t)expectedBytes.unsignedLongLongValue ||
        access(url.fileSystemRepresentation, R_OK) != 0) {
        if (error) *error = Failure(
            [NSString stringWithFormat:@"%@ 必须是大小与清单一致的可读普通文件", label]);
        return nil;
    }
    NSString *actual = ONFKernariumLinuxFileSHA256Labeled(url, label, error);
    if (!actual) return nil;
    struct stat after = {};
    if (lstat(url.fileSystemRepresentation, &after) != 0 ||
        after.st_dev != before.st_dev || after.st_ino != before.st_ino ||
        after.st_size != before.st_size ||
        after.st_mtimespec.tv_sec != before.st_mtimespec.tv_sec ||
        after.st_mtimespec.tv_nsec != before.st_mtimespec.tv_nsec ||
        after.st_ctimespec.tv_sec != before.st_ctimespec.tv_sec ||
        after.st_ctimespec.tv_nsec != before.st_ctimespec.tv_nsec) {
        if (error) *error = Failure(
            [NSString stringWithFormat:@"%@ 在完整性校验期间发生变化", label]);
        return nil;
    }
    return actual;
}

static BOOL ONFKernariumLinuxEnsureReadOnlyRootfs(NSURL *rootfs, NSError **error) {
    struct stat current = {};
    if (lstat(rootfs.fileSystemRepresentation, &current) != 0) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(@"无法检查 Linux rootfs", errno);
        return NO;
    }
    if (!S_ISREG(current.st_mode) || current.st_size <= 0) {
        if (error) *error = Failure(@"Linux rootfs 必须是非空普通镜像文件");
        return NO;
    }
    if ((current.st_mode & 0222) != 0) {
        const mode_t mode = (current.st_mode & 0777) & ~((mode_t)0222);
        if (chmod(rootfs.fileSystemRepresentation, mode) != 0) {
            if (error) *error = ONFKernariumLinuxPOSIXFailure(@"无法将 Linux rootfs 设为只读", errno);
            return NO;
        }
        if (lstat(rootfs.fileSystemRepresentation, &current) != 0 ||
            (current.st_mode & 0222) != 0) {
            if (error) *error = Failure(@"Linux rootfs 只读权限设置未生效");
            return NO;
        }
    }
    return YES;
}

static BOOL ONFKernariumLinuxCreateSparseOverlay(NSURL *overlay, unsigned long long expectedBytes,
                                                  NSError **error) {
    if (!expectedBytes || expectedBytes > (unsigned long long)INT64_MAX) {
        if (error) *error = Failure(@"Linux overlay 声明大小无效");
        return NO;
    }
    NSString *temporaryName = [NSString stringWithFormat:@".%@.creating-%@",
                               overlay.lastPathComponent, NSUUID.UUID.UUIDString];
    NSURL *temporary = [overlay.URLByDeletingLastPathComponent URLByAppendingPathComponent:temporaryName];
    int descriptor = open(temporary.fileSystemRepresentation,
                          O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0644);
    if (descriptor < 0) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(@"无法创建 Linux sparse overlay 临时文件", errno);
        return NO;
    }
    int failure = 0;
    if (fchmod(descriptor, 0644) != 0) failure = errno;
    if (!failure && ftruncate(descriptor, (off_t)expectedBytes) != 0) failure = errno;
    if (!failure && fsync(descriptor) != 0) failure = errno;
    struct stat created = {};
    if (!failure && fstat(descriptor, &created) != 0) failure = errno;
    if (!failure && (!S_ISREG(created.st_mode) || created.st_size != (off_t)expectedBytes)) {
        if (error) *error = Failure(@"Linux sparse overlay 创建结果大小不符");
        close(descriptor);
        unlink(temporary.fileSystemRepresentation);
        return NO;
    }
    if (!failure && expectedBytes &&
        (unsigned long long)created.st_blocks * 512ULL >= expectedBytes) {
        if (error) *error = Failure(@"Linux overlay 未按稀疏文件创建，拒绝占用等量物理空间");
        close(descriptor);
        unlink(temporary.fileSystemRepresentation);
        return NO;
    }
    if (descriptor >= 0) {
        if (!failure && close(descriptor) != 0) failure = errno;
        else if (failure) close(descriptor);
        descriptor = -1;
    }
    if (!failure && rename(temporary.fileSystemRepresentation, overlay.fileSystemRepresentation) != 0)
        failure = errno;
    if (failure) {
        const int code = failure;
        unlink(temporary.fileSystemRepresentation);
        if (error) *error = ONFKernariumLinuxPOSIXFailure(@"创建 Linux sparse overlay 失败", code);
        return NO;
    }
    int directory = open(overlay.URLByDeletingLastPathComponent.fileSystemRepresentation,
                         O_RDONLY | O_CLOEXEC);
    if (directory >= 0) {
        (void)fsync(directory);
        close(directory);
    }
    return YES;
}

static BOOL ONFKernariumLinuxEnsureOverlay(NSURL *overlay, unsigned long long expectedBytes,
                                           BOOL required, NSError **error) {
    struct stat current = {};
    if (lstat(overlay.fileSystemRepresentation, &current) == 0) {
        if (!S_ISREG(current.st_mode)) {
            if (error) *error = Failure(@"Linux overlay 必须是普通文件，不能是目录或符号链接");
            return NO;
        }
        if (current.st_size != (off_t)expectedBytes) {
            if (error) *error = Failure(@"Linux overlay 文件大小与清单声明不符");
            return NO;
        }
        if (chmod(overlay.fileSystemRepresentation, 0644) != 0) {
            if (error) *error = ONFKernariumLinuxPOSIXFailure(@"无法设置 Linux overlay 可写权限", errno);
            return NO;
        }
        return YES;
    }
    const int missingCode = errno;
    if (missingCode != ENOENT) {
        if (error) *error = ONFKernariumLinuxPOSIXFailure(@"无法检查 Linux overlay", missingCode);
        return NO;
    }
    if (required) {
        if (error) *error = Failure(@"清单声明包含 Linux overlay，但导入文件夹中缺少该文件");
        return NO;
    }
    return ONFKernariumLinuxCreateSparseOverlay(overlay, expectedBytes, error);
}

static NSDictionary *ONFKernariumLinuxValidatePackage(NSURL *folder, NSDictionary *manifest,
                                                      NSError **error) {
    const BOOL idroidmonyBackend =
        [manifest[@"backend"] isEqual:ONFKernariumLinuxIDroidmonyBackend];
    const BOOL kernariumBackend =
        [manifest[@"backend"] isEqual:ONFKernariumLinuxBackend];
    if (![manifest[@"format"] isEqual:@4] ||
        (!kernariumBackend && !idroidmonyBackend) ||
        (idroidmonyBackend &&
         ![manifest[@"linuxRuntime"] isEqual:ONFKernariumLinuxIDroidmonyRuntime]) ||
        (kernariumBackend && manifest[@"linuxRuntime"]) ||
        ![manifest[@"device"] isEqual:@"iPhone11,8"] ||
        ![manifest[@"board"] isEqual:@"n841ap"] ||
        ![manifest[@"osVersion"] isEqual:@"18.7.13"] ||
        ![manifest[@"build"] isEqual:@"22H401"]) {
        *error = Failure(@"Kernarium 用户态包必须匹配 iPhone XR / n841ap / iOS 18.7.13 (22H401)");
        return nil;
    }
    id packageMode = manifest[@"packageMode"];
    const BOOL compact = [packageMode isEqual:ONFKernariumLinuxCompactPackageMode];
    if (idroidmonyBackend && !compact) {
        *error = Failure(@"iDroidmony JIT 后端只支持 compact-image-boot 包");
        return nil;
    }
    if (packageMode && !compact) {
        *error = Failure(@"format 4 包声明了不支持的 packageMode");
        return nil;
    }
    BOOL externalPackage = NO;
    BOOL overlayIncluded = NO;
    if (!ONFKernariumLinuxReadBoolean(manifest[@"externalPackage"], &externalPackage) ||
        !externalPackage ||
        !ONFKernariumLinuxReadBoolean(manifest[@"overlayIncluded"], &overlayIncluded)) {
        *error = Failure(@"format 4 包必须是外置 Linux 包，并明确声明 overlay 是否随包提供");
        return nil;
    }
    if (compact && overlayIncluded) {
        *error = Failure(@"compact-image-boot 包不能内嵌数据盘或 overlay");
        return nil;
    }

    NSError *problem = nil;
    NSURL *rootfs = ONFKernariumLinuxResolvePath(folder, manifest[@"linuxRootfs"], YES, &problem);
    NSURL *overlay = compact || !rootfs ? nil :
        ONFKernariumLinuxResolvePath(folder, manifest[@"overlay"], NO, &problem);
    NSURL *dataDisk = compact && rootfs ?
        ONFKernariumLinuxResolvePath(folder, manifest[@"dataDisk"], NO, &problem) : nil;
    NSURL *kernel = idroidmonyBackend ?
        ONFKernariumLinuxResolvePath(folder, manifest[@"kernelArtifact"], YES, &problem) : nil;
    NSURL *initrd = idroidmonyBackend ?
        ONFKernariumLinuxResolvePath(folder, manifest[@"initrdArtifact"], YES, &problem) : nil;
    if (!rootfs || (!compact && !overlay) || (compact && !dataDisk)) {
        *error = problem ?: Failure(@"format 4 必须声明 Linux rootfs 与对应的 overlay/dataDisk 路径");
        return nil;
    }
    if (idroidmonyBackend &&
        (!kernel || !initrd ||
         ![manifest[@"kernelArtifact"] isEqual:@"linux-Image"] ||
         ![manifest[@"initrdArtifact"] isEqual:@"linux-initrd.gz"])) {
        *error = problem ?: Failure(@"iDroidmony 包必须声明 linux-Image 与 linux-initrd.gz 普通文件");
        return nil;
    }
    if (!ONFKernariumLinuxUsableUBDPath(rootfs.path) ||
        (!compact && !ONFKernariumLinuxUsableUBDPath(overlay.path)) ||
        (compact && !ONFKernariumLinuxUsableUBDPath(dataDisk.path))) {
        *error = Failure(@"Linux 镜像路径含内核命令行无法表示的空白、引号、逗号或冒号；请把固件目录放在无空格路径");
        return nil;
    }
    if (compact) {
        struct stat dataAttributes = {};
        if (![manifest[@"linuxRootfs"] isEqual:@"linux-rootfs.erofs"] ||
            ![manifest[@"rootfsFormat"] isEqual:@"erofs"] ||
            ![rootfs.pathExtension.lowercaseString isEqual:@"erofs"] ||
            !ONFKernariumLinuxIsEROFS(rootfs, &problem)) {
            *error = problem ?: Failure(@"compact-image-boot 必须提供已封装的 EROFS Linux rootfs");
            return nil;
        }
        if (![manifest[@"dataDisk"] isEqual:@"linux-data.img"] ||
            ![manifest[@"imageInit"] isEqual:@"/sbin/init"]) {
            *error = Failure(@"compact-image-boot 的 dataDisk 或 imageInit 声明无效");
            return nil;
        }
        if (lstat(dataDisk.fileSystemRepresentation, &dataAttributes) == 0) {
            if (!S_ISREG(dataAttributes.st_mode) ||
                ONFKernariumLinuxSameFile(rootfs, dataDisk)) {
                *error = Failure(@"compact Linux 数据盘必须是独立普通文件，不能与 rootfs 相同");
                return nil;
            }
        } else if (errno != ENOENT) {
            *error = ONFKernariumLinuxPOSIXFailure(@"无法检查 compact Linux 数据盘", errno);
            return nil;
        }
    } else if (![rootfs.pathExtension.lowercaseString isEqual:@"ext4"] ||
               !ONFKernariumLinuxIsExt4(rootfs, &problem)) {
        *error = problem ?: Failure(@"Linux rootfs 必须是已封装的 ext4 镜像，而不是目录或裸文件树");
        return nil;
    }

    NSDictionary *artifacts = manifest[@"artifacts"];
    if (![artifacts isKindOfClass:NSDictionary.class]) {
        *error = Failure(@"format 4 清单缺少 artifacts 元数据");
        return nil;
    }
    long long rootfsBytes = 0, overlayGiB = 0, overlayBytes = 0;
    long long kernelBytes = 0, initrdBytes = 0;
    const long long minimumRootfsBytes = (long long)(compact
        ? ONFKernariumLinuxCompactMinimumRootfsBytes
        : ONFKernariumLinuxMinimumRootfsBytes);
    const long long maximumRootfsBytes = (long long)(compact
        ? ONFKernariumLinuxCompactMaximumRootfsBytes
        : ONFKernariumLinuxMaximumRootfsBytes);
    const long long minimumOverlayGiB = compact ? ONFKernariumLinuxCompactOverlayGiB : 1;
    const long long maximumOverlayGiB = compact ? ONFKernariumLinuxCompactOverlayGiB : 32;
    if (!ONFModernReadInteger(artifacts[@"rootfsBytes"],
                              minimumRootfsBytes, maximumRootfsBytes, &rootfsBytes) ||
        !ONFModernReadInteger(manifest[@"overlayGiB"], minimumOverlayGiB,
                              maximumOverlayGiB, &overlayGiB) ||
        !ONFModernReadInteger(artifacts[@"overlayGiB"], minimumOverlayGiB,
                              maximumOverlayGiB, NULL) ||
        !ONFModernReadInteger(artifacts[@"overlayBytes"], 1, LLONG_MAX, &overlayBytes) ||
        overlayBytes != overlayGiB * (long long)ONFKernariumLinuxOverlayGiB) {
        *error = Failure(@"format 4 rootfs 大小或 overlay/dataDisk 声明无效");
        return nil;
    }
    BOOL artifactOverlayIncluded = NO;
    NSString *expectedRootfsFormat = compact ? @"erofs" : @"ext4";
    if (!ONFKernariumLinuxReadBoolean(artifacts[@"overlayIncluded"], &artifactOverlayIncluded) ||
        artifactOverlayIncluded != overlayIncluded ||
        ![artifacts[@"overlayGiB"] isEqualToNumber:@(overlayGiB)] ||
        ![artifacts[@"overlayBytes"] isEqualToNumber:@(overlayBytes)] ||
        ![artifacts[@"rootfsFormat"] isEqual:expectedRootfsFormat]) {
        *error = Failure(@"format 4 顶层与 artifacts overlay/rootfs 声明不一致");
        return nil;
    }
    if (!ONFKernariumLinuxIsSHA256(manifest[@"rootfsSHA256"]) ||
        !ONFKernariumLinuxIsSHA256(artifacts[@"linuxRootfsSha256"]) ||
        ![manifest[@"rootfsSHA256"] isEqual:artifacts[@"linuxRootfsSha256"]]) {
        *error = Failure(@"Linux rootfs 清单缺少一致的 SHA-256 摘要");
        return nil;
    }
    if (compact) {
        long long dataDiskGiB = 0, dataLayout = 0, apiVersion = 0;
        const BOOL compactMetadata =
            !manifest[@"overlay"] && !manifest[@"overlaySHA256"] &&
            !artifacts[@"overlaySha256"] &&
            ONFModernReadInteger(manifest[@"dataDiskGiB"],
                                 ONFKernariumLinuxCompactOverlayGiB,
                                 ONFKernariumLinuxCompactOverlayGiB, &dataDiskGiB) &&
            ONFModernReadInteger(artifacts[@"dataDiskGiB"],
                                 ONFKernariumLinuxCompactOverlayGiB,
                                 ONFKernariumLinuxCompactOverlayGiB, NULL) &&
            ONFModernReadInteger(manifest[@"dataLayout"],
                                 ONFKernariumLinuxCompactDataLayout,
                                 ONFKernariumLinuxCompactDataLayout, &dataLayout) &&
            ONFModernReadInteger(artifacts[@"dataLayout"],
                                 ONFKernariumLinuxCompactDataLayout,
                                 ONFKernariumLinuxCompactDataLayout, NULL) &&
            ONFModernReadInteger(artifacts[@"dataDiskBytes"], 1, LLONG_MAX, NULL) &&
            [artifacts[@"dataDiskBytes"] isEqualToNumber:@(overlayBytes)] &&
            ONFModernReadInteger(artifacts[@"imageBootApiVersion"],
                                 ONFKernariumLinuxImageBootAPIVersion,
                                 ONFKernariumLinuxImageBootAPIVersion, &apiVersion) &&
            [manifest[@"ikernelArtifact"] isEqual:@"ikernel"] &&
            [manifest[@"overlayGiB"] isEqualToNumber:@(dataDiskGiB)] &&
            [artifacts[@"overlayGiB"] isEqualToNumber:@(dataDiskGiB)] &&
            (unsigned long long)rootfsBytes % ONFKernariumLinuxCompactRootfsAlignment == 0 &&
            ONFKernariumLinuxIsSHA256(artifacts[@"initSha256"]) &&
            ONFKernariumLinuxIsSHA256(artifacts[@"fwprepSha256"]) &&
            ONFKernariumLinuxIsSHA256(artifacts[@"ikernelSha256"]) &&
            ONFModernReadInteger(artifacts[@"compactDataSeedBytes"],
                                 1, LLONG_MAX, NULL) &&
            ONFKernariumLinuxIsSHA256(artifacts[@"compactDataSeedSha256"]);
        if (!compactMetadata) {
            *error = Failure(@"compact-image-boot 的 API 65 数据盘或固件摘要声明无效");
            return nil;
        }
        if (idroidmonyBackend &&
            (!ONFModernReadInteger(artifacts[@"kernelBytes"], 1,
                                   (long long)ONFKernariumLinuxMaximumGuestInputBytes,
                                   &kernelBytes) ||
             !ONFModernReadInteger(artifacts[@"initrdBytes"], 1,
                                   (long long)ONFKernariumLinuxMaximumGuestInputBytes,
                                   &initrdBytes) ||
             !ONFKernariumLinuxIsSHA256(artifacts[@"kernelSha256"]) ||
             !ONFKernariumLinuxIsSHA256(artifacts[@"initrdSha256"]))) {
            *error = Failure(@"iDroidmony 包缺少 kernel/initrd 大小或 SHA-256 声明");
            return nil;
        }
    } else {
        if (!ONFKernariumLinuxIsSHA256(manifest[@"overlaySHA256"]) ||
            !ONFKernariumLinuxIsSHA256(artifacts[@"overlaySha256"]) ||
            ![manifest[@"overlaySHA256"] isEqual:artifacts[@"overlaySha256"]]) {
            *error = Failure(@"Linux overlay 清单缺少一致的 SHA-256 摘要");
            return nil;
        }
    }

    struct stat rootAttributes = {};
    if (lstat(rootfs.fileSystemRepresentation, &rootAttributes) != 0 ||
        !S_ISREG(rootAttributes.st_mode) ||
        rootAttributes.st_size != (off_t)rootfsBytes ||
        ![NSFileManager.defaultManager isReadableFileAtPath:rootfs.path]) {
        *error = Failure(@"Linux rootfs 必须是可读、大小与清单一致的普通镜像");
        return nil;
    }
    if (idroidmonyBackend) {
        struct stat kernelAttributes = {};
        struct stat initrdAttributes = {};
        if (lstat(kernel.fileSystemRepresentation, &kernelAttributes) != 0 ||
            !S_ISREG(kernelAttributes.st_mode) ||
            kernelAttributes.st_size != (off_t)kernelBytes ||
            ![NSFileManager.defaultManager isReadableFileAtPath:kernel.path] ||
            lstat(initrd.fileSystemRepresentation, &initrdAttributes) != 0 ||
            !S_ISREG(initrdAttributes.st_mode) ||
            initrdAttributes.st_size != (off_t)initrdBytes ||
            ![NSFileManager.defaultManager isReadableFileAtPath:initrd.path] ||
            ONFKernariumLinuxSameFile(rootfs, kernel) ||
            ONFKernariumLinuxSameFile(rootfs, initrd) ||
            ONFKernariumLinuxSameFile(kernel, initrd) ||
            ONFKernariumLinuxSameFile(dataDisk, kernel) ||
            ONFKernariumLinuxSameFile(dataDisk, initrd)) {
            *error = Failure(@"iDroidmony kernel/initrd 必须是独立、可读且大小与清单一致的普通文件");
            return nil;
        }
    }
    struct stat overlayAttributes = {};
    if (!compact) {
        if (lstat(overlay.fileSystemRepresentation, &overlayAttributes) == 0) {
            if (!S_ISREG(overlayAttributes.st_mode) ||
                overlayAttributes.st_size != (off_t)overlayBytes ||
                ONFKernariumLinuxSameFile(rootfs, overlay)) {
                *error = Failure(@"Linux overlay 必须是独立且大小正确的普通文件，不能与 rootfs 相同");
                return nil;
            }
        } else if (errno != ENOENT || overlayIncluded) {
            *error = overlayIncluded
                ? Failure(@"清单声明包含 Linux overlay，但导入文件夹中缺少该文件")
                : ONFKernariumLinuxPOSIXFailure(@"无法检查 Linux overlay", errno);
            return nil;
        }
    }

    NSDictionary *hostlink = manifest[@"hostlink"];
    long long guestPort = 0, tcpPort = 0;
    BOOL guestGPUPayloadVerified = NO;
    if (idroidmonyBackend) {
        if (![hostlink isKindOfClass:NSDictionary.class] ||
            ![hostlink[@"transport"] isEqual:@"virtio-console"] ||
            ![hostlink[@"panelPort"] isEqual:@"ctl"] ||
            ![hostlink[@"provisioningPort"] isEqual:@"snd"] ||
            ![hostlink[@"devicePort"] isEqual:@"dev"] ||
            !ONFModernReadInteger(hostlink[@"tcpPort"], 0, 0, &tcpPort)) {
            *error = Failure(@"iDroidmony hostlink 必须固定为 ctl/snd/dev virtio-console 且关闭 TCP panel");
            return nil;
        }
        id gpuPayload = manifest[@"gpuPayload"];
        if (gpuPayload) {
            if (![gpuPayload isKindOfClass:NSDictionary.class] ||
                !ONFKernariumLinuxReadBoolean(gpuPayload[@"verified"],
                                              &guestGPUPayloadVerified) ||
                (guestGPUPayloadVerified &&
                 (![gpuPayload[@"rendererService"] isEqual:@"SBRendererService"] ||
                  ![gpuPayload[@"wireVersion"] isEqual:@3] ||
                  ![gpuPayload[@"deviceComputeProbe"] isEqual:@"passed"]))) {
                *error = Failure(@"iDroidmony guest GPU payload 缺少已验证的 SBRendererService/wire/device probe 清单");
                return nil;
            }
        }
    } else {
        if (![hostlink isKindOfClass:NSDictionary.class] ||
            ![hostlink[@"transport"] isEqual:@"vsock"] ||
            !ONFModernReadInteger(hostlink[@"guestPort"], 27042, 27042, &guestPort) ||
            !ONFModernReadInteger(hostlink[@"tcpPort"], 0, 0, &tcpPort)) {
            *error = Failure(@"format 4 hostlink 必须固定为 guest vsock 27042 且关闭 TCP panel");
            return nil;
        }
    }

    long long memory = 4096, processors = 4, width = 828, height = 1792, dpi = 326;
    NSDictionary *display = [manifest[@"display"] isKindOfClass:NSDictionary.class]
        ? manifest[@"display"] : @{};
    const BOOL validConfiguration =
        ONFModernReadInteger(manifest[@"memoryMiB"] ?: @4096, 2048, 8192, &memory) &&
        ONFModernReadInteger(manifest[@"vcpuCount"] ?: @4, 1, 8, &processors) &&
        ONFModernReadInteger(display[@"width"] ?: @828, 320, 4096, &width) &&
        ONFModernReadInteger(display[@"height"] ?: @1792, 320, 4096, &height) &&
        ONFModernReadInteger(display[@"dotsPerInch"] ?: @326, 72, 640, &dpi);
    if (!validConfiguration) {
        *error = Failure(@"Kernarium Linux 内存、CPU 或显示参数超出支持范围");
        return nil;
    }

    NSMutableDictionary *resolved = [manifest mutableCopy];
    resolved[@"_onfLinuxRootfsURL"] = rootfs;
    resolved[@"_onfLinuxRootfsSHA256"] = manifest[@"rootfsSHA256"];
    resolved[@"_onfLinuxRootfsExpectedBytes"] = @((unsigned long long)rootfsBytes);
    resolved[@"_onfLinuxImageBoot"] = @(compact);
    resolved[@"_onfLinuxRuntime"] = idroidmonyBackend
        ? ONFKernariumLinuxIDroidmonyRuntime
        : ONFKernariumLinuxKernariumRuntime;
    if (compact) {
        resolved[@"_onfLinuxImageInit"] = manifest[@"imageInit"];
        resolved[@"_onfLinuxDataDiskURL"] = dataDisk;
        resolved[@"_onfLinuxDataDiskGiB"] = manifest[@"dataDiskGiB"];
        resolved[@"_onfLinuxDataDiskExpectedBytes"] = @((unsigned long long)overlayBytes);
        resolved[@"_onfLinuxDataLayout"] = manifest[@"dataLayout"];
        resolved[@"_onfLinuxImageBootAPIVersion"] = artifacts[@"imageBootApiVersion"];
        if (idroidmonyBackend) {
            resolved[@"_onfLinuxKernelURL"] = kernel;
            resolved[@"_onfLinuxKernelExpectedBytes"] =
                @((unsigned long long)kernelBytes);
            resolved[@"_onfLinuxKernelSHA256"] = artifacts[@"kernelSha256"];
            resolved[@"_onfLinuxInitrdURL"] = initrd;
            resolved[@"_onfLinuxInitrdExpectedBytes"] =
                @((unsigned long long)initrdBytes);
            resolved[@"_onfLinuxInitrdSHA256"] = artifacts[@"initrdSha256"];
        }
    } else {
        resolved[@"_onfLinuxOverlayURL"] = overlay;
        resolved[@"_onfLinuxOverlayExpectedBytes"] = @((unsigned long long)overlayBytes);
        resolved[@"_onfLinuxOverlayIncluded"] = @(overlayIncluded);
    }
    resolved[@"_onfLinuxPayloadVerified"] = @NO;
    resolved[@"_onfLinuxGuestGPUPayloadVerified"] = @(guestGPUPayloadVerified);
    resolved[@"_onfLinuxMemoryMiB"] = @(memory);
    resolved[@"_onfLinuxProcessorCount"] = @(processors);
    resolved[@"_onfLinuxDisplayWidth"] = @(width);
    resolved[@"_onfLinuxDisplayHeight"] = @(height);
    resolved[@"_onfLinuxDPI"] = @(dpi);
    resolved[@"_onfLinuxGuestGPUPayloadVerified"] = @(guestGPUPayloadVerified);
    resolved[@"_onfLinuxGuestSignatureVerification"] = @NO;
    resolved[@"_onfLinuxAppleBootAuthorizationRequired"] = @NO;
    resolved[@"_onfLinuxSignaturePolicy"] = ONFKernariumLinuxSignaturePolicy;
    return resolved;
}

static NSDictionary *ONFKernariumLinuxVerifyPackage(NSDictionary *resolved, NSError **error) {
    NSURL *rootfs = resolved[@"_onfLinuxRootfsURL"];
    NSString *expectedSHA256 = resolved[@"_onfLinuxRootfsSHA256"];
    NSNumber *expectedRootfsBytes = resolved[@"_onfLinuxRootfsExpectedBytes"];
    NSString *runtime = resolved[@"_onfLinuxRuntime"];
    const BOOL idroidmonyRuntime =
        [runtime isEqual:ONFKernariumLinuxIDroidmonyRuntime];
    const BOOL kernariumRuntime =
        runtime == nil || [runtime isEqual:ONFKernariumLinuxKernariumRuntime];
    NSURL *kernel = resolved[@"_onfLinuxKernelURL"];
    NSURL *initrd = resolved[@"_onfLinuxInitrdURL"];
    NSString *expectedKernelSHA256 = resolved[@"_onfLinuxKernelSHA256"];
    NSString *expectedInitrdSHA256 = resolved[@"_onfLinuxInitrdSHA256"];
    NSNumber *expectedKernelBytes = resolved[@"_onfLinuxKernelExpectedBytes"];
    NSNumber *expectedInitrdBytes = resolved[@"_onfLinuxInitrdExpectedBytes"];
    NSNumber *imageBootValue = resolved[@"_onfLinuxImageBoot"];
    const BOOL imageBoot = [imageBootValue isKindOfClass:NSNumber.class] &&
                           imageBootValue.boolValue;
    NSURL *overlay = resolved[@"_onfLinuxOverlayURL"];
    NSURL *dataDisk = resolved[@"_onfLinuxDataDiskURL"];
    NSNumber *expectedOverlayBytes = resolved[@"_onfLinuxOverlayExpectedBytes"];
    NSNumber *overlayIncludedValue = resolved[@"_onfLinuxOverlayIncluded"];
    if ((!idroidmonyRuntime && !kernariumRuntime) ||
        ![rootfs isKindOfClass:NSURL.class] ||
        !ONFKernariumLinuxIsSHA256(expectedSHA256) ||
        ![expectedRootfsBytes isKindOfClass:NSNumber.class] ||
        (!imageBoot && (![overlay isKindOfClass:NSURL.class] ||
                        ![expectedOverlayBytes isKindOfClass:NSNumber.class] ||
                        ![overlayIncludedValue isKindOfClass:NSNumber.class])) ||
        (imageBoot && (![dataDisk isKindOfClass:NSURL.class] ||
                       ![resolved[@"_onfLinuxDataDiskExpectedBytes"] isKindOfClass:NSNumber.class] ||
                       ![resolved[@"_onfLinuxDataDiskGiB"] isKindOfClass:NSNumber.class] ||
                       ![resolved[@"_onfLinuxDataLayout"] isKindOfClass:NSNumber.class] ||
                       ![resolved[@"_onfLinuxImageInit"] isEqual:@"/sbin/init"])) ||
        (idroidmonyRuntime &&
         (![kernel isKindOfClass:NSURL.class] ||
          ![initrd isKindOfClass:NSURL.class] ||
          !ONFKernariumLinuxIsSHA256(expectedKernelSHA256) ||
          !ONFKernariumLinuxIsSHA256(expectedInitrdSHA256) ||
          ![expectedKernelBytes isKindOfClass:NSNumber.class] ||
          ![expectedInitrdBytes isKindOfClass:NSNumber.class]))) {
        if (error) *error = Failure(@"format 4 包缺少完整校验所需的元数据");
        return nil;
    }

    struct stat before = {};
    if (lstat(rootfs.fileSystemRepresentation, &before) != 0 ||
        !S_ISREG(before.st_mode) ||
        before.st_size != (off_t)expectedRootfsBytes.unsignedLongLongValue) {
        if (error) *error = Failure(@"Linux rootfs 在完整性校验前发生变化");
        return nil;
    }
    if (!ONFKernariumLinuxEnsureReadOnlyRootfs(rootfs, error) ||
        !(imageBoot ? ONFKernariumLinuxIsEROFS(rootfs, error)
                    : ONFKernariumLinuxIsExt4(rootfs, error))) return nil;
    struct stat hashStart = {};
    if (lstat(rootfs.fileSystemRepresentation, &hashStart) != 0 ||
        hashStart.st_size != before.st_size ||
        hashStart.st_dev != before.st_dev || hashStart.st_ino != before.st_ino) {
        if (error) *error = Failure(@"Linux rootfs 在完整性校验前发生变化");
        return nil;
    }
    NSString *actualSHA256 = ONFKernariumLinuxFileSHA256(rootfs, error);
    if (!actualSHA256) return nil;
    if (![actualSHA256 isEqual:expectedSHA256]) {
        if (error) *error = Failure(@"Linux rootfs 的 SHA-256 与固件清单不符");
        return nil;
    }
    struct stat after = {};
    if (lstat(rootfs.fileSystemRepresentation, &after) != 0 ||
        after.st_dev != hashStart.st_dev || after.st_ino != hashStart.st_ino ||
        after.st_size != hashStart.st_size ||
        after.st_mtimespec.tv_sec != hashStart.st_mtimespec.tv_sec ||
        after.st_mtimespec.tv_nsec != hashStart.st_mtimespec.tv_nsec ||
        after.st_ctimespec.tv_sec != hashStart.st_ctimespec.tv_sec ||
        after.st_ctimespec.tv_nsec != hashStart.st_ctimespec.tv_nsec) {
        if (error) *error = Failure(@"Linux rootfs 在完整性校验期间发生变化");
        return nil;
    }
    if (imageBoot) {
        if (ONFKernariumLinuxSameFile(rootfs, dataDisk)) {
            if (error) *error = Failure(@"Linux rootfs 与数据盘不能指向同一文件");
            return nil;
        }
        struct stat diskAttributes = {};
        if (lstat(dataDisk.fileSystemRepresentation, &diskAttributes) == 0) {
            if (!S_ISREG(diskAttributes.st_mode)) {
                if (error) *error = Failure(@"Linux 数据盘必须是普通文件，不能是目录或符号链接");
                return nil;
            }
        } else if (errno != ENOENT) {
            if (error) *error = ONFKernariumLinuxPOSIXFailure(@"无法检查 Linux 数据盘", errno);
            return nil;
        }
    } else {
        if (ONFKernariumLinuxSameFile(rootfs, overlay)) {
            if (error) *error = Failure(@"Linux rootfs 与 overlay 不能指向同一文件");
            return nil;
        }
        if (!ONFKernariumLinuxEnsureOverlay(
                overlay, expectedOverlayBytes.unsignedLongLongValue,
                overlayIncludedValue.boolValue, error)) return nil;
        if (ONFKernariumLinuxSameFile(rootfs, overlay)) {
            if (error) *error = Failure(@"Linux rootfs 与 overlay 不能指向同一文件");
            return nil;
        }
    }

    if (idroidmonyRuntime) {
        if (ONFKernariumLinuxSameFile(rootfs, kernel) ||
            ONFKernariumLinuxSameFile(rootfs, initrd) ||
            ONFKernariumLinuxSameFile(dataDisk, kernel) ||
            ONFKernariumLinuxSameFile(dataDisk, initrd) ||
            ONFKernariumLinuxSameFile(kernel, initrd)) {
            if (error) *error = Failure(
                @"iDroidmony rootfs、kernel、initrd 与数据盘必须指向独立文件");
            return nil;
        }
        NSString *actualKernelSHA256 =
            ONFKernariumLinuxVerifiedGuestInput(
                kernel, expectedKernelBytes, @"iDroidmony Linux kernel", error);
        if (!actualKernelSHA256) return nil;
        if (![actualKernelSHA256 isEqual:expectedKernelSHA256]) {
            if (error) *error = Failure(
                @"iDroidmony Linux kernel 的 SHA-256 与固件清单不符");
            return nil;
        }
        NSString *actualInitrdSHA256 =
            ONFKernariumLinuxVerifiedGuestInput(
                initrd, expectedInitrdBytes, @"iDroidmony Linux initrd", error);
        if (!actualInitrdSHA256) return nil;
        if (![actualInitrdSHA256 isEqual:expectedInitrdSHA256]) {
            if (error) *error = Failure(
                @"iDroidmony Linux initrd 的 SHA-256 与固件清单不符");
            return nil;
        }
    }

    NSMutableDictionary *verified = [resolved mutableCopy];
    verified[@"_onfLinuxRootfsSHA256"] = actualSHA256;
    verified[@"_onfLinuxPayloadVerified"] = @YES;
    return verified;
}
