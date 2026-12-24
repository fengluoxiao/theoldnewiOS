// GPL-2.0-or-later. Assemble a generic AArch64 QEMU package from an already
// prepared, user-owned guest bundle. Raw IPSW members are not boot media.

static BOOL ONFModernGuestTreeContainsSymlink(NSURL *root, NSError **error)
{
    NSNumber *rootLink = nil;
    if (![root getResourceValue:&rootLink forKey:NSURLIsSymbolicLinkKey error:error] || rootLink.boolValue) {
        if (error && !*error) *error = ONFModernFailure(@"客体输入目录不能是符号链接", root.path, 90);
        return YES;
    }
    NSDirectoryEnumerator *entries = [NSFileManager.defaultManager enumeratorAtURL:root
        includingPropertiesForKeys:@[NSURLIsSymbolicLinkKey, NSURLIsRegularFileKey, NSURLIsDirectoryKey]
        options:0 errorHandler:^BOOL(NSURL *url, NSError *problem) {
            if (error && !*error) *error = problem;
            return NO;
        }];
    for (NSURL *entry in entries) {
        NSNumber *link = nil;
        if (![entry getResourceValue:&link forKey:NSURLIsSymbolicLinkKey error:error] || link.boolValue) {
            if (error && !*error) *error = ONFModernFailure(@"客体输入目录不能包含符号链接", entry.path, 91);
            return YES;
        }
    }
    return error && *error;
}

static unsigned long long ONFModernGuestTreeBytes(NSURL *root, NSError **error)
{
    NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:root.path error:error];
    if (!attributes) return 0;
    if ([attributes[NSFileType] isEqual:NSFileTypeRegular])
        return [attributes[NSFileSize] unsignedLongLongValue];
    if (![attributes[NSFileType] isEqual:NSFileTypeDirectory]) {
        if (error) *error = ONFModernFailure(@"客体输入只能包含普通文件和目录", root.lastPathComponent, 92);
        return 0;
    }
    unsigned long long total = 0;
    NSDirectoryEnumerator *entries = [NSFileManager.defaultManager enumeratorAtURL:root
        includingPropertiesForKeys:@[NSURLIsRegularFileKey, NSURLIsDirectoryKey]
        options:0 errorHandler:^BOOL(NSURL *url, NSError *problem) {
            if (error && !*error) *error = problem;
            return NO;
        }];
    for (NSURL *entry in entries) {
        NSDictionary *item = [NSFileManager.defaultManager attributesOfItemAtPath:entry.path error:error];
        if (!item) return 0;
        if ([item[NSFileType] isEqual:NSFileTypeRegular]) {
            unsigned long long size = [item[NSFileSize] unsignedLongLongValue];
            if (ULLONG_MAX - total < size) {
                if (error) *error = ONFModernFailure(@"客体输入总大小溢出", nil, 93);
                return 0;
            }
            total += size;
        } else if (![item[NSFileType] isEqual:NSFileTypeDirectory]) {
            if (error) *error = ONFModernFailure(@"客体输入只能包含普通文件和目录", entry.lastPathComponent, 92);
            return 0;
        }
    }
    return total;
}

static NSURL *ONFModernGuestInput(NSURL *root, id relative, BOOL directory, NSError **error)
{
    return ONFModernComponent(root, relative, directory, error);
}

static NSLock *ONFModernGuestPackageAssemblyLock(void)
{
    static NSLock *lock;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ lock = [NSLock new]; });
    return lock;
}

static BOOL ONFModernRemoveAbandonedGuestPackageStaging(NSError **error)
{
    NSFileManager *manager = NSFileManager.defaultManager;
    NSURL *library = Library();
    NSArray<NSString *> *names = [manager contentsOfDirectoryAtPath:library.path error:error];
    if (!names) return NO;
    for (NSString *name in names) {
        if (![name hasPrefix:@".format2-"]) continue;
        NSURL *candidate = [library URLByAppendingPathComponent:name isDirectory:YES];
        NSDictionary *attributes = [manager attributesOfItemAtPath:candidate.path error:error];
        if (!attributes) return NO;
        // Never follow a link while recovering a partial import.
        if ([attributes[NSFileType] isEqual:NSFileTypeSymbolicLink] ||
            ![attributes[NSFileType] isEqual:NSFileTypeDirectory]) continue;
        if (![manager removeItemAtURL:candidate error:error]) return NO;
    }
    return YES;
}

static NSURL *ONFModernCreateGuestPackageLocked(NSURL *inputRoot,
                                                 NSDictionary *sourceRecord,
                                                 NSError **error)
{
    if (ONFModernGuestTreeContainsSymlink(inputRoot, error)) return nil;
    NSURL *descriptorURL = [inputRoot URLByAppendingPathComponent:@"guest-inputs.json"];
    NSData *descriptorData = [NSData dataWithContentsOfURL:descriptorURL options:0 error:error];
    NSDictionary *descriptor = descriptorData ? [NSJSONSerialization JSONObjectWithData:descriptorData
        options:NSJSONReadingFragmentsAllowed error:error] : nil;
    if (![descriptor isKindOfClass:NSDictionary.class] ||
        ![descriptor[@"schema"] isEqual:@1] ||
        ![descriptor[@"backend"] isEqual:@"aarch64-qemu-virt"]) {
        if (error && !*error) *error = ONFModernFailure(@"缺少受支持的 guest-inputs.json",
            @"需声明 schema=1、backend=aarch64-qemu-virt 及已准备的 UEFI、ESP、OS、SystemOS 文件", 94);
        return nil;
    }
    NSString *product = [sourceRecord[@"device"] isKindOfClass:NSString.class] ? sourceRecord[@"device"] : nil;
    NSString *version = [sourceRecord[@"version"] isKindOfClass:NSString.class] ? sourceRecord[@"version"] : nil;
    NSString *build = [sourceRecord[@"build"] isKindOfClass:NSString.class] ? sourceRecord[@"build"] : nil;
    if (!product.length || !version.length || !build.length ||
        ![descriptor[@"product"] isEqual:product] ||
        ![descriptor[@"osVersion"] isEqual:version] ||
        ![descriptor[@"build"] isEqual:build] ||
        ![descriptor[@"machine"] isEqual:product]) {
        if (error) *error = ONFModernFailure(@"客体输入与所选 IPSW 版本不匹配",
            [NSString stringWithFormat:@"所选 %@ / iOS %@ / %@；输入目录必须声明完全相同的 product、osVersion、build 和 machine", product ?: @"未知", version ?: @"未知", build ?: @"未知"], 95);
        return nil;
    }
    NSDictionary *inputFiles = [descriptor[@"files"] isKindOfClass:NSDictionary.class]
        ? descriptor[@"files"] : nil;
    NSSet *required = [NSSet setWithArray:@[@"firmware", @"variables", @"esp", @"os", @"systemOS"]];
    if (![inputFiles isKindOfClass:NSDictionary.class] ||
        ![[NSSet setWithArray:inputFiles.allKeys] isEqualToSet:required]) {
        if (error) *error = ONFModernFailure(@"客体输入文件清单不完整",
            @"files 必须且只能包含 firmware、variables、esp、os、systemOS", 96);
        return nil;
    }
    NSURL *firmware = ONFModernGuestInput(inputRoot, inputFiles[@"firmware"], NO, error);
    NSURL *variables = ONFModernGuestInput(inputRoot, inputFiles[@"variables"], NO, error);
    NSURL *esp = ONFModernGuestInput(inputRoot, inputFiles[@"esp"], YES, error);
    NSURL *os = ONFModernGuestInput(inputRoot, inputFiles[@"os"], NO, error);
    NSURL *systemOS = ONFModernGuestInput(inputRoot, inputFiles[@"systemOS"], NO, error);
    if (!firmware || !variables || !esp || !os || !systemOS) return nil;
    NSDictionary *firmwareAttributes = [NSFileManager.defaultManager attributesOfItemAtPath:firmware.path error:error];
    NSDictionary *variablesAttributes = [NSFileManager.defaultManager attributesOfItemAtPath:variables.path error:error];
    if (!firmwareAttributes || !variablesAttributes) return nil;
    unsigned long long firmwareBytes = [firmwareAttributes[NSFileSize] unsignedLongLongValue];
    unsigned long long variablesBytes = [variablesAttributes[NSFileSize] unsignedLongLongValue];
    if (firmwareBytes < 1024 * 1024 || firmwareBytes > 64ull * 1024 * 1024 ||
        firmwareBytes != variablesBytes) {
        if (error) *error = ONFModernFailure(@"UEFI code/variables 镜像尺寸不匹配",
            @"两者须为 1–64 MiB 且尺寸相同", 97);
        return nil;
    }
    if (!ONFModernValidateDiskInput(os, @"OS", error) ||
        !ONFModernValidateDiskInput(systemOS, @"SystemOS", error) ||
        !ONFModernValidateEFIBootApplication(esp, error)) return nil;

    unsigned long long inputBytes = 0;
    for (NSURL *url in @[firmware, variables, esp, os, systemOS]) {
        unsigned long long bytes = ONFModernGuestTreeBytes(url, error);
        if (error && *error) return nil;
        if (ULLONG_MAX - inputBytes < bytes) {
            if (error) *error = ONFModernFailure(@"客体输入总大小溢出", nil, 93);
            return nil;
        }
        inputBytes += bytes;
    }
    NSDictionary *filesystem = [NSFileManager.defaultManager attributesOfFileSystemForPath:Library().path error:error];
    if (!filesystem) return nil;
    unsigned long long freeBytes = [filesystem[NSFileSystemFreeSize] unsignedLongLongValue];
    unsigned long long reserve = MAX(512ull << 20, inputBytes / 20);
    if (inputBytes > ULLONG_MAX - reserve || freeBytes < inputBytes + reserve) {
        if (error) *error = ONFModernFailure(@"手机可用空间不足，未开始复制客体镜像",
            [NSString stringWithFormat:@"需要约 %@ 可用空间；当前 %@",
                [NSByteCountFormatter stringFromByteCount:
                    (long long)MIN(inputBytes + reserve, (unsigned long long)LLONG_MAX)
                    countStyle:NSByteCountFormatterCountStyleFile],
                [NSByteCountFormatter stringFromByteCount:
                    (long long)MIN(freeBytes, (unsigned long long)LLONG_MAX)
                    countStyle:NSByteCountFormatterCountStyleFile]], 98);
        return nil;
    }

    NSFileManager *manager = NSFileManager.defaultManager;
    NSURL *staging = [Library() URLByAppendingPathComponent:
        [@".format2-" stringByAppendingString:NSUUID.UUID.UUIDString] isDirectory:YES];
    NSError *problem = nil;
    if (![manager createDirectoryAtURL:staging withIntermediateDirectories:NO attributes:nil error:&problem]) {
        if (error) *error = problem;
        return nil;
    }
    NSDictionary<NSString *, NSURL *> *sources = @{
        @"firmware.fd":firmware, @"variables.fd":variables,
        @"OS.dmg":os, @"SystemOS.dmg":systemOS,
    };
    for (NSString *name in sources) {
        if (![manager copyItemAtURL:sources[name] toURL:[staging URLByAppendingPathComponent:name] error:&problem]) break;
    }
    NSURL *stagedESP = [staging URLByAppendingPathComponent:@"esp" isDirectory:YES];
    if (!problem && ![manager copyItemAtURL:esp toURL:stagedESP error:&problem]) {}
    if (problem) {
        [manager removeItemAtURL:staging error:nil];
        if (error) *error = problem;
        return nil;
    }

    long long cpus = 4, memory = 6144, tb = 256, width = 1376, height = 1024, contacts = 10;
    if ((descriptor[@"vcpuCount"] && !ONFModernReadInteger(descriptor[@"vcpuCount"], 1, 8, &cpus)) ||
        (descriptor[@"memoryMiB"] && !ONFModernReadInteger(descriptor[@"memoryMiB"], 2048, 12288, &memory)) ||
        (descriptor[@"tbSizeMiB"] && !ONFModernReadInteger(descriptor[@"tbSizeMiB"], 64, 1024, &tb))) {
        [manager removeItemAtURL:staging error:nil];
        if (error) *error = ONFModernFailure(@"客体 CPU 或内存配置无效", nil, 99);
        return nil;
    }
    NSDictionary *displayInput = [descriptor[@"display"] isKindOfClass:NSDictionary.class] ? descriptor[@"display"] : @{};
    if ((displayInput[@"width"] && !ONFModernReadInteger(displayInput[@"width"], 320, 4096, &width)) ||
        (displayInput[@"height"] && !ONFModernReadInteger(displayInput[@"height"], 320, 4096, &height)) ||
        (displayInput[@"maximumContacts"] && !ONFModernReadInteger(displayInput[@"maximumContacts"], 1, 10, &contacts))) {
        [manager removeItemAtURL:staging error:nil];
        if (error) *error = ONFModernFailure(@"客体显示或触控配置无效", nil, 100);
        return nil;
    }
    NSString *name = [descriptor[@"name"] isKindOfClass:NSString.class] ? descriptor[@"name"] :
        [NSString stringWithFormat:@"%@ · iOS %@", product, version];
    NSDictionary *manifest = @{
        @"format":@2, @"backend":@"aarch64-qemu-virt", @"name":name,
        @"machine":product, @"product":product, @"osVersion":version, @"build":build,
        @"vcpuCount":@(cpus), @"memoryMiB":@(memory), @"tbSizeMiB":@(tb),
        @"display":@{@"width":@(width), @"height":@(height), @"maximumContacts":@(contacts)},
        @"files":@{@"firmware":@"firmware.fd", @"variables":@"variables.fd",
            @"esp":@"esp", @"os":@"OS.dmg", @"systemOS":@"SystemOS.dmg"},
        @"preparation":@{@"inputsValidated":@YES, @"guestBootVerified":@NO,
            @"source":@"prepared-guest-inputs", @"inputBytes":@(inputBytes)},
    };
    NSData *manifestData = [NSJSONSerialization dataWithJSONObject:manifest options:NSJSONWritingPrettyPrinted error:&problem];
    NSURL *manifestURL = [staging URLByAppendingPathComponent:@"firmware.json"];
    if (!manifestData || ![manifestData writeToURL:manifestURL options:NSDataWritingAtomic error:&problem] ||
        !ONFModernValidateManifest(staging, manifest, &problem)) {
        [manager removeItemAtURL:staging error:nil];
        if (error) *error = problem ?: ONFModernFailure(@"format-2 客体包校验失败", nil, 101);
        return nil;
    }
    NSURL *destination = [Library() URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
    if (![manager moveItemAtURL:staging toURL:destination error:&problem]) {
        [manager removeItemAtURL:staging error:nil];
        if (error) *error = problem;
        return nil;
    }
    return destination;
}

static NSURL *ONFModernCreateGuestPackage(NSURL *inputRoot,
                                          NSDictionary *sourceRecord,
                                          NSError **error)
{
    NSLock *lock = ONFModernGuestPackageAssemblyLock();
    if (![lock tryLock]) {
        if (error) *error = ONFModernFailure(@"已有客体镜像正在组装",
            @"等待当前文件复制结束后，再启动下一次组装。", 102);
        return nil;
    }
    @try {
        if (!ONFModernRemoveAbandonedGuestPackageStaging(error)) return nil;
        return ONFModernCreateGuestPackageLocked(inputRoot, sourceRecord, error);
    } @finally {
        [lock unlock];
    }
}
