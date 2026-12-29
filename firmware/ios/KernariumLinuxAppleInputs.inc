// GPL-2.0-or-later. Apple BuildManifest inputs for compact Kernarium Linux.
#import <CommonCrypto/CommonDigest.h>
#import <fcntl.h>
#import <sys/stat.h>
#import <unistd.h>

static NSString *const ONFKernariumLinuxCompactComponentPlan = @"compact-linux-exact-three";
static NSString *const ONFKernariumLinuxAppleDevice = @"iPhone11,8";
static NSString *const ONFKernariumLinuxAppleBoard = @"n841ap";
static NSString *const ONFKernariumLinuxAppleVersion = @"18.7.13";
static NSString *const ONFKernariumLinuxAppleBuild = @"22H401";

static NSArray<NSDictionary *> *ONFKernariumLinuxAppleInputPlan(void) {
    return @[
        @{ @"component": @"DeviceTree",
           @"file": @"DeviceTree.n841ap.im4p",
           @"bytes": @(37026ULL),
           @"manifestSHA384": @"2822c463c4e98fb2f9a74b25faf699cfc9ad7299e50977e3f60301c16903e13a62f802e722ba54a3d5867ff975dd65e4" },
        @{ @"component": @"Cryptex1,SystemOS",
           @"file": @"094-32062-048.dmg.aea",
           @"bytes": @(1677721600ULL),
           @"manifestSHA384": @"f88a1e6d804e9436c8a1bb428b530bd89005db7795f3b2103fb8c80eb71f68ab6d6c27ba94985fa1e95c0ce3b1a71cbb" },
        @{ @"component": @"OS",
           @"file": @"094-31934-048.dmg.aea",
           @"bytes": @(6576668672ULL),
           @"manifestSHA384": @"29a745ad915645f616561d617d16b48116a8ba4fab38012a70633a577eac6a8522e4babe7b5bd4f1d1a31798eae9eb39" },
    ];
}

static NSString *ONFKernariumLinuxHexData(NSData *data) {
    if (![data isKindOfClass:NSData.class] || !data.length) return nil;
    NSMutableString *hex = [NSMutableString stringWithCapacity:data.length * 2];
    const uint8_t *bytes = data.bytes;
    for (NSUInteger index = 0; index < data.length; ++index)
        [hex appendFormat:@"%02x", bytes[index]];
    return hex;
}

static BOOL ONFKernariumLinuxRecordIdentity(NSDictionary *record) {
    return [record isKindOfClass:NSDictionary.class] &&
        [record[@"device"] isEqual:ONFKernariumLinuxAppleDevice] &&
        [record[@"board"] isEqual:ONFKernariumLinuxAppleBoard] &&
        [record[@"version"] isEqual:ONFKernariumLinuxAppleVersion] &&
        [record[@"build"] isEqual:ONFKernariumLinuxAppleBuild];
}

static NSDictionary *ONFKernariumLinuxStagedManifest(NSDictionary *record, NSDictionary *receipt,
                                                     NSMutableDictionary *identityOut,
                                                     NSError **error) {
    NSURL *folder = [record[@"folder"] isKindOfClass:NSURL.class] ? record[@"folder"] : nil;
    if (!folder || ![receipt[@"stagingRevision"] isEqual:@(IPSWRangeStagingRevision)]) {
        if (error) *error = Failure(@"Apple 组件暂存记录缺少可复核的 BuildManifest 与暂存版本");
        return nil;
    }
    NSURL *manifestURL = [[folder URLByAppendingPathComponent:@"components" isDirectory:YES]
        URLByAppendingPathComponent:@"BuildManifest.plist"];
    NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:manifestURL.path error:nil];
    unsigned long long length = [attributes[NSFileSize] unsignedLongLongValue];
    NSData *data = [attributes[NSFileType] isEqual:NSFileTypeRegular] && length > 0 &&
        length <= (16ULL << 20) ? [NSData dataWithContentsOfURL:manifestURL] : nil;
    NSString *manifestHash = data ? IPSWRangeSHA256(data.bytes, data.length) : nil;
    NSString *receiptHash = [receipt[@"manifestSHA256"] isKindOfClass:NSString.class]
        ? [receipt[@"manifestSHA256"] lowercaseString] : nil;
    NSString *pinnedHash = [record[@"buildManifestSHA256"] isKindOfClass:NSString.class]
        ? [record[@"buildManifestSHA256"] lowercaseString] : nil;
    if (!manifestHash || ![manifestHash isEqual:receiptHash] ||
        (pinnedHash.length && ![manifestHash isEqual:pinnedHash])) {
        if (error) *error = Failure(@"Apple BuildManifest.plist 与暂存摘要或目录钉值不符");
        return nil;
    }
    id plist = [NSPropertyListSerialization propertyListWithData:data options:NSPropertyListImmutable
                                                             format:nil error:error];
    if (![plist isKindOfClass:NSDictionary.class]) {
        if (error && !*error) *error = Failure(@"Apple BuildManifest.plist 无法解析");
        return nil;
    }
    NSDictionary *build = plist;
    if (![build[@"ProductVersion"] isEqual:ONFKernariumLinuxAppleVersion] ||
        ![build[@"ProductBuildVersion"] isEqual:ONFKernariumLinuxAppleBuild]) {
        if (error) *error = Failure(@"Apple BuildManifest 的版本或 Build 与 iPhone XR / 22H401 不符");
        return nil;
    }
    NSDictionary *identity = IPSWRangeSelectIdentity(build, record, error);
    if (!identity) return nil;
    if (![receipt[@"identity"] isEqual:(identity[@"Info"] ?: @{})] ||
        ![receipt[@"product"] isEqual:ONFKernariumLinuxAppleDevice] ||
        ![receipt[@"board"] isEqual:ONFKernariumLinuxAppleBoard] ||
        ![receipt[@"version"] isEqual:ONFKernariumLinuxAppleVersion] ||
        ![receipt[@"build"] isEqual:ONFKernariumLinuxAppleBuild]) {
        if (error) *error = Failure(@"Apple 组件暂存收据与 iPhone XR / 22H401 身份不符");
        return nil;
    }
    if (identityOut) {
        [identityOut setValue:(identity[@"Info"] ?: @{}) forKey:@"identity"];
    }
    return identity[@"Manifest"];
}

static NSDictionary *ONFKernariumLinuxVerifyStagedTargets(NSDictionary *record,
    BOOL (^canceled)(void),
    void (^progress)(NSString *component, uint64_t done, uint64_t total),
    NSError **error) {
    NSDictionary *receipt = IPSWReadStagedComponents(record);
    if (!receipt) {
        if (error) *error = Failure(@"未找到可复核的 Apple 组件暂存收据或组件大小不符");
        return nil;
    }
    NSMutableDictionary *identity = [NSMutableDictionary dictionary];
    NSDictionary *manifest = ONFKernariumLinuxStagedManifest(record, receipt, identity, error);
    if (!manifest) return nil;
    NSDictionary *components = receipt[@"components"];
    if (![components isKindOfClass:NSDictionary.class]) {
        if (error) *error = Failure(@"Apple 组件暂存收据缺少 components");
        return nil;
    }
    NSArray<NSDictionary *> *plan = ONFKernariumLinuxAppleInputPlan();
    if (!IPSWUsesExactComponentPlan(record) || [components count] != plan.count) {
        if (error) *error = Failure(@"compact Apple 暂存收据必须且只能包含三个输入组件");
        return nil;
    }
    NSURL *directory = [record[@"folder"] URLByAppendingPathComponent:@"components" isDirectory:YES];
    NSMutableArray<NSDictionary *> *verified = [NSMutableArray arrayWithCapacity:plan.count];
    for (NSDictionary *target in plan) {
        if (canceled && canceled()) {
            if (error) *error = Failure(@"Apple 输入校验已取消");
            return nil;
        }
        NSString *component = target[@"component"];
        NSString *fileName = target[@"file"];
        NSNumber *expectedBytes = target[@"bytes"];
        NSString *expectedManifestDigest = target[@"manifestSHA384"];
        NSDictionary *manifestItem = [manifest[component] isKindOfClass:NSDictionary.class]
            ? manifest[component] : nil;
        NSDictionary *manifestInfo = [manifestItem[@"Info"] isKindOfClass:NSDictionary.class]
            ? manifestItem[@"Info"] : nil;
        NSString *member = [manifestInfo[@"Path"] isKindOfClass:NSString.class]
            ? manifestInfo[@"Path"] : nil;
        NSData *manifestDigest = IPSWRangeDigestData(manifestItem[@"Digest"]);
        NSDictionary *entry = [components[component] isKindOfClass:NSDictionary.class]
            ? components[component] : nil;
        if (!manifestItem || !member.length ||
            ![IPSWRangeSafeFileName(member) isEqual:fileName] ||
            !manifestDigest ||
            ![ONFKernariumLinuxHexData(manifestDigest) isEqual:expectedManifestDigest] ||
            ![entry isKindOfClass:NSDictionary.class] ||
            ![entry[@"member"] isEqual:member] ||
            ![entry[@"file"] isEqual:fileName] ||
            ![entry[@"bytes"] isEqual:expectedBytes] ||
            ![entry[@"manifestDigest"] isKindOfClass:NSString.class]) {
            if (error) *error = Failure([NSString stringWithFormat:@"Apple 输入 %@ 的路径、大小或 SHA-384 与 22H401 清单不符", fileName]);
            return nil;
        }
        id recordedDigest = entry[@"manifestDigest"];
        NSString *recordedHex = nil;
        if ([recordedDigest isKindOfClass:NSString.class]) {
            NSData *decoded = IPSWRangeDigestData(recordedDigest);
            recordedHex = decoded ? ONFKernariumLinuxHexData(decoded) : nil;
        }
        if (![recordedHex.lowercaseString isEqual:expectedManifestDigest]) {
            if (error) *error = Failure([NSString stringWithFormat:@"Apple 输入 %@ 的暂存摘要与清单不符", fileName]);
            return nil;
        }
        NSURL *url = [directory URLByAppendingPathComponent:fileName];
        NSError *verifyError = nil;
        NSData *transferDigest = nil;
        if (!IPSWRangeVerifyReceiptComponent(url, entry, manifestDigest, canceled,
            ^(uint64_t done, uint64_t total) {
                if (progress) progress(component, done, total);
            }, &transferDigest, &verifyError) ||
            transferDigest.length != CC_SHA384_DIGEST_LENGTH) {
            if (error) *error = Failure([NSString stringWithFormat:@"Apple 输入 %@（%@）校验失败：%@",
                component, fileName, verifyError.localizedDescription ?: @"正文、CRC 或摘要不符"]);
            return nil;
        }
        NSString *transferDigestHex = ONFKernariumLinuxHexData(transferDigest);
        BOOL usesAEA = IPSWRangeEntryUsesAEA(entry);
        if (!transferDigestHex.length ||
            (usesAEA ? [transferDigestHex isEqual:expectedManifestDigest]
                     : ![transferDigestHex isEqual:expectedManifestDigest])) {
            if (error) *error = Failure([NSString stringWithFormat:
                @"Apple 输入 %@ 的原始文件 SHA-384 与传输摘要策略不符", fileName]);
            return nil;
        }
        [verified addObject:@{
            @"component": component, @"file": fileName, @"url": url,
            @"bytes": expectedBytes,
            @"manifestSHA384": expectedManifestDigest,
            @"transferSHA384": transferDigestHex,
            @"record": record,
        }];
    }
    return @{ @"components": verified.copy, @"record": record,
              @"identity": identity[@"identity"] ?: @{} };
}

static NSDictionary *ONFKernariumLinuxFindVerifiedAppleInputs(
    BOOL (^canceled)(void),
    void (^progress)(NSString *component, uint64_t done, uint64_t total),
    NSError **error) {
    NSArray<NSDictionary *> *records = IPSWRecords();
    NSMutableArray<NSDictionary *> *candidates = [NSMutableArray array];
    for (NSDictionary *record in records) {
        if (!ONFKernariumLinuxRecordIdentity(record) ||
            !IPSWUsesExactComponentPlan(record) ||
            ![IPSWReadStagedComponents(record) isKindOfClass:NSDictionary.class]) continue;
        [candidates addObject:record];
    }
    NSError *lastError = nil;
    for (NSDictionary *candidate in candidates) {
        NSDictionary *verified = ONFKernariumLinuxVerifyStagedTargets(
            candidate, canceled, progress, &lastError);
        if (verified) return verified;
        if (canceled && canceled()) break;
    }
    if (error) *error = lastError ?: Failure(
        @"未找到 iPhone XR / 22H401 的 compact exact-three 暂存输入；不会复用完整 19 项缓存");
    return nil;
}

static NSDictionary *ONFKernariumLinuxCompactDownloadRecord(void) {
    for (NSDictionary *record in IPSWRecords()) {
        if (ONFKernariumLinuxRecordIdentity(record) && IPSWUsesExactComponentPlan(record))
            return record;
    }
    NSDictionary *catalogEntry = nil;
    for (NSDictionary *entry in IPSWLocalFirmwareCatalog()) {
        if (ONFKernariumLinuxRecordIdentity(entry)) {
            catalogEntry = entry;
            break;
        }
    }
    if (!catalogEntry) return nil;
    NSMutableDictionary *record = [catalogEntry mutableCopy];
    record[@"componentPlan"] = ONFKernariumLinuxCompactComponentPlan;
    record[@"components"] = IPSWCompactLinuxRequiredComponents();
    record[@"name"] = @"iPhone XR · 底层 Linux Apple 输入（3 项）";
    return record.copy;
}
