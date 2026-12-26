// GPL-2.0-or-later. Local complete IPSW staging uses the shared bounded ZIP reader.
// A complete IPSW imported into the app is still only a source archive. This
// path performs the same bounded ZIP/CRC checks as the CDN range path and
// writes the same non-bootable component receipt. It deliberately never
// decrypts AEA members or turns the receipt into launch authorization.
static BOOL IPSWHasLocalArchive(NSDictionary *record) {
    NSURL *folder = [record[@"folder"] isKindOfClass:NSURL.class] ? record[@"folder"] : nil;
    if (!folder) return NO;
    NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:
        [folder URLByAppendingPathComponent:@"firmware.ipsw"].path error:nil];
    return [attributes[NSFileType] isEqual:NSFileTypeRegular] && [attributes[NSFileSize] unsignedLongLongValue] > 21;
}

static NSArray<NSDictionary *> *IPSWLocalFirmwareCatalog(void) {
    NSData *data = [NSData dataWithContentsOfURL:[NSBundle.mainBundle URLForResource:@"FirmwareCatalog" withExtension:@"json"]];
    id root = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    id entries = [root isKindOfClass:NSDictionary.class] ? root[@"firmwares"] : nil;
    return [entries isKindOfClass:NSArray.class] ? entries : @[];
}

static NSData *IPSWLocalRead(NSURL *archiveURL, uint64_t offset, uint64_t length, NSError **error) {
    if (!length || length > (64ull << 20) || offset > (uint64_t)INT64_MAX - length) {
        if (error) *error = IPSWRangeError(47, @"Local IPSW read exceeds the bounded range"); return nil;
    }
    int fd = open(archiveURL.fileSystemRepresentation, O_RDONLY | O_NOFOLLOW);
    if (fd < 0) { if (error) *error = IPSWRangeError(47, @"无法打开本地 IPSW"); return nil; }
    NSMutableData *data = [NSMutableData dataWithLength:(NSUInteger)length]; size_t done = 0;
    while (done < (size_t)length) {
        ssize_t count = pread(fd, (uint8_t *)data.mutableBytes + done, (size_t)length - done, (off_t)(offset + done));
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) { close(fd); if (error) *error = IPSWRangeError(47, @"本地 IPSW 在读取时提前结束"); return nil; }
        done += (size_t)count;
    }
    close(fd); return data;
}

static NSURL *IPSWLocalFetchMember(NSURL *archiveURL, NSURL *directory,
    NSDictionary *member, NSData *expectedDigest, BOOL (^canceled)(void),
    void (^progress)(uint64_t, uint64_t), NSError **error) {
    NSString *name = member[@"name"], *fileName = IPSWRangeSafeFileName(name);
    if (!fileName) { if (error) *error = IPSWRangeError(31, @"Unsafe IPSW member filename"); return nil; }
    NSURL *finalURL = [directory URLByAppendingPathComponent:fileName];
    if ([NSFileManager.defaultManager fileExistsAtPath:finalURL.path]) {
        if (IPSWRangeVerifyZIPMember(finalURL, member, expectedDigest, canceled)) {
            if (progress) progress([member[@"compressed"] unsignedLongLongValue], [member[@"compressed"] unsignedLongLongValue]);
            return finalURL;
        }
        if (canceled && canceled()) { if (error) *error = IPSWRangeError(25, @"本地 IPSW 处理已取消"); return nil; }
        if (![NSFileManager.defaultManager removeItemAtURL:finalURL error:error]) return nil;
    }
    if (![NSFileManager.defaultManager createDirectoryAtURL:directory withIntermediateDirectories:YES attributes:nil error:error]) return nil;
    uint64_t compressed = [member[@"compressed"] unsignedLongLongValue], offset = [member[@"data"] unsignedLongLongValue];
    uint64_t size = [member[@"size"] unsignedLongLongValue];
    BOOL stored = [member[@"method"] intValue] == 0;
    if (!compressed || !size || compressed > IPSWMemberMaximumSize || size > IPSWMemberMaximumSize ||
        offset > (uint64_t)INT64_MAX - compressed || (stored && compressed != size)) {
        if (error) *error = IPSWRangeError(39, @"IPSW component exceeds the safety bound"); return nil;
    }
    if (!IPSWRangeCheckFreeSpace(directory, fileName, compressed + (stored ? 0 : size), error)) return nil;
    NSURL *temporary = [directory URLByAppendingPathComponent:[@".local-" stringByAppendingString:NSUUID.UUID.UUIDString]];
    int in = open(archiveURL.fileSystemRepresentation, O_RDONLY | O_NOFOLLOW);
    int out = open(temporary.fileSystemRepresentation, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    if (in < 0 || out < 0) {
        if (in >= 0) close(in); if (out >= 0) close(out);
        [NSFileManager.defaultManager removeItemAtURL:temporary error:nil];
        if (error) *error = IPSWRangeError(47, @"无法读取本地 IPSW 组件"); return nil;
    }
    uint8_t *buffer = malloc(1 << 20); uint64_t done = 0; BOOL ok = buffer != NULL;
    uint32_t crc = crc32(0L, Z_NULL, 0);
    while (ok && done < compressed) {
        if (canceled && canceled()) { ok = NO; if (error) *error = IPSWRangeError(25, @"本地 IPSW 处理已取消"); break; }
        size_t length = (size_t)MIN((uint64_t)(1 << 20), compressed - done);
        ssize_t got = pread(in, buffer, length, (off_t)(offset + done));
        if (got < 0 && errno == EINTR) continue;
        if (got <= 0 || !IPSWRangeWriteAt(out, buffer, (size_t)got, done)) { ok = NO; if (error) *error = IPSWRangeError(47, @"本地 IPSW 组件读取失败"); break; }
        if (stored) crc = crc32(crc, buffer, (uInt)got);
        done += (size_t)got; if (progress) progress(done, compressed);
    }
    if (!buffer && error) *error = IPSWRangeError(24, @"Not enough memory to verify a component");
    if (buffer) free(buffer);
    if (ok && stored && crc != [member[@"crc"] unsignedIntValue]) {
        ok = NO; if (error) *error = IPSWRangeError(35, @"本地 IPSW 原样组件 CRC32 不匹配");
    }
    if (ok && fsync(out) != 0) { ok = NO; if (error && !*error) *error = IPSWRangeError(33, @"无法持久化本地 IPSW 组件"); }
    close(in);
    if (close(out) != 0 && ok) { ok = NO; if (error && !*error) *error = IPSWRangeError(33, @"无法关闭本地 IPSW 暂存文件"); }
    if (ok && canceled && canceled()) { ok = NO; if (error) *error = IPSWRangeError(25, @"本地 IPSW 处理已取消"); }
    if (ok) {
        ok = stored ? [NSFileManager.defaultManager moveItemAtURL:temporary toURL:finalURL error:error]
                    : IPSWRangeInflate(temporary, finalURL, member, canceled, progress, error);
        if (ok && expectedDigest && !IPSWRangeVerifyZIPMember(finalURL, member, expectedDigest, canceled)) {
            [NSFileManager.defaultManager removeItemAtURL:finalURL error:nil];
            ok = NO;
            if (error) *error = IPSWRangeError(35, @"解压后的 IPSW 组件未通过 Apple BuildManifest Digest 校验");
        }
    }
    [NSFileManager.defaultManager removeItemAtURL:temporary error:nil];
    return ok ? finalURL : nil;
}

static NSDictionary *IPSWLocalResolveRecord(NSDictionary *record, NSDictionary *build,
    NSArray<NSDictionary *> *catalog, NSError **error) {
    NSString *buildVersion = [build[@"ProductVersion"] isKindOfClass:NSString.class] ? build[@"ProductVersion"] : nil;
    NSString *buildNumber = [build[@"ProductBuildVersion"] isKindOfClass:NSString.class] ? build[@"ProductBuildVersion"] : nil;
    NSString *recordVersion = [record[@"version"] isKindOfClass:NSString.class] ? record[@"version"] : nil;
    NSString *recordBuild = [record[@"build"] isKindOfClass:NSString.class] ? record[@"build"] : nil;
    NSString *recordDevice = [record[@"device"] isKindOfClass:NSString.class] ? record[@"device"] : nil;
    NSString *recordBoard = [record[@"board"] isKindOfClass:NSString.class] ? record[@"board"] : nil;
    NSMutableArray *matches = [NSMutableArray array];
    NSArray *candidates = catalog ?: @[];
    for (NSDictionary *candidate in candidates) {
        if (![candidate isKindOfClass:NSDictionary.class]) continue;
        if (![candidate[@"version"] isEqual:buildVersion] || ![candidate[@"build"] isEqual:buildNumber]) continue;
        if (recordVersion.length && ![candidate[@"version"] isEqual:recordVersion]) continue;
        if (recordBuild.length && ![candidate[@"build"] isEqual:recordBuild]) continue;
        if (recordDevice.length && ![candidate[@"device"] isEqual:recordDevice]) continue;
        if (recordBoard.length && ![candidate[@"board"] isEqual:recordBoard]) continue;
        if (!candidate[@"device"] || !candidate[@"board"] || !candidate[@"version"] || !candidate[@"build"]) continue;
        NSError *identityError = nil;
        if (IPSWRangeSelectIdentity(build, candidate, &identityError)) [matches addObject:candidate];
    }
    if (!matches.count) {
        if (error) *error = IPSWRangeError(40, @"本地 IPSW 的 BuildManifest 与内置设备目录不匹配；请选对应机型和版本");
        return nil;
    }
    if (matches.count != 1) {
        if (error) *error = IPSWRangeError(41, @"本地 IPSW 匹配到多个设备身份，已拒绝含糊选择");
        return nil;
    }
    NSMutableDictionary *resolved = [matches.firstObject mutableCopy];
    for (NSString *key in @[@"folder", @"name"]) if (record[key]) resolved[key] = record[key];
    return resolved;
}

static NSDictionary *IPSWStageLocalArchive(NSURL *archiveURL, NSDictionary *record, NSURL *folder, NSArray<NSDictionary *> *catalog,
    BOOL (^canceled)(void), void (^progress)(NSString *, uint64_t, uint64_t), NSDictionary **resolvedRecord, NSError **error) {
    if (error) *error = nil;
    if (![archiveURL isFileURL] || !archiveURL.path.length) {
        if (error) *error = IPSWRangeError(47, @"本地 IPSW 路径无效"); return nil;
    }
    NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:archiveURL.path error:error];
    if (![attributes[NSFileType] isEqual:NSFileTypeRegular]) { if (error && !*error) *error = IPSWRangeError(47, @"导入目录中没有 IPSW 文件"); return nil; }
    uint64_t total = [attributes[NSFileSize] unsignedLongLongValue];
    IPSWZIPRead read = ^NSData *(uint64_t offset, uint64_t length, NSError **readError) { return IPSWLocalRead(archiveURL, offset, length, readError); };
    NSDictionary *archive = IPSWZIPOpenArchive(total, read, error); if (!archive) return nil;
    NSError *manifestError = nil;
    NSDictionary *manifestMember = IPSWZIPFindMember(archive, read, @"BuildManifest.plist", &manifestError);
    if (!manifestMember) {
        // Some old IPSWs have only Restore.plist. The legacy extractor checks
        // its CRC and parses it. A broken or duplicate BuildManifest cannot
        // take this fallback, and neither can a known modern catalog record.
        if ([manifestError.domain isEqual:IPSWRangeErrorDomain] && manifestError.code == IPSWZIPMissingMember &&
            !IPSWRequiredComponents(record).count) {
            NSError *restoreError = nil;
            if (IPSWZIPFindMember(archive, read, @"Restore.plist", &restoreError)) return nil;
            if (restoreError && !([restoreError.domain isEqual:IPSWRangeErrorDomain] && restoreError.code == IPSWZIPMissingMember))
                manifestError = restoreError;
        }
        if (error) *error = manifestError;
        return nil;
    }
    if (![manifestMember[@"size"] unsignedLongLongValue] ||
        [manifestMember[@"size"] unsignedLongLongValue] > IPSWManifestMaximumSize) {
        if (error) *error = IPSWRangeError(43, @"BuildManifest.plist exceeds the 16 MiB safety limit"); return nil;
    }
    NSURL *components = [folder URLByAppendingPathComponent:@"components" isDirectory:YES];
    NSURL *manifestURL = IPSWLocalFetchMember(archiveURL, components, manifestMember,
        IPSWRangeDigestData(record[@"buildManifestSHA256"]), canceled,
        ^(uint64_t done, uint64_t count) { if (progress) progress(@"BuildManifest", done, count); }, error);
    if (!manifestURL) return nil;
    NSData *manifestData = [NSData dataWithContentsOfURL:manifestURL options:NSDataReadingMappedIfSafe error:error];
    id object = manifestData ? [NSPropertyListSerialization propertyListWithData:manifestData options:NSPropertyListImmutable format:nil error:error] : nil;
    if (![object isKindOfClass:NSDictionary.class]) { if (error && !*error) *error = IPSWRangeError(43, @"本地 IPSW 的 BuildManifest.plist 无效"); return nil; }
    NSDictionary *build = object;
    NSString *pinnedManifestHash = [record[@"buildManifestSHA256"] isKindOfClass:NSString.class]
        ? record[@"buildManifestSHA256"] : nil;
    if (pinnedManifestHash.length &&
        ![[IPSWRangeSHA256(manifestData.bytes, manifestData.length) lowercaseString]
            isEqualToString:[pinnedManifestHash lowercaseString]]) {
        if (error) *error = IPSWRangeError(44, @"本地 IPSW 的 BuildManifest 与内置 Apple 清单摘要不匹配");
        return nil;
    }
    NSString *buildVersion = [build[@"ProductVersion"] isKindOfClass:NSString.class] ? build[@"ProductVersion"] : nil;
    NSString *buildNumber = [build[@"ProductBuildVersion"] isKindOfClass:NSString.class] ? build[@"ProductBuildVersion"] : nil;
    if (!buildVersion.length || !buildNumber.length) {
        if (error) *error = IPSWRangeError(44, @"本地 IPSW 清单缺少系统版本或构建号"); return nil;
    }
    // Older iPhoneOS/iOS IPSWs stay on the established extraction path. The
    // modern component staging contract begins at iOS 17 and above.
    if (buildVersion.doubleValue < 17.0) return nil;
    if (!catalog.count) catalog = IPSWLocalFirmwareCatalog();
    NSDictionary *resolved = IPSWLocalResolveRecord(record, build, catalog, error); if (!resolved) return nil;
    NSString *pinnedResolvedManifestHash = [resolved[@"buildManifestSHA256"] isKindOfClass:NSString.class]
        ? resolved[@"buildManifestSHA256"] : nil;
    if (pinnedResolvedManifestHash.length &&
        ![[IPSWRangeSHA256(manifestData.bytes, manifestData.length) lowercaseString]
            isEqualToString:[pinnedResolvedManifestHash lowercaseString]]) {
        if (error) *error = IPSWRangeError(44, @"本地 IPSW 的 BuildManifest 与内置 Apple 清单摘要不匹配");
        return nil;
    }
    if (resolvedRecord) *resolvedRecord = resolved;
    NSArray *required = IPSWRequiredComponents(resolved);
    NSDictionary *identity = IPSWRangeSelectIdentity(build, resolved, error); if (!identity) return nil;
    NSDictionary *manifest = identity[@"Manifest"];
    NSArray *componentNames = IPSWComponentsForIdentity(required, manifest);
    NSMutableDictionary *componentFiles = [NSMutableDictionary dictionary]; NSMutableArray *personalization = [NSMutableArray array];
    NSMutableDictionary *claimedNames = [@{@"buildmanifest.plist":@"BuildManifest.plist",
        @".range-cache":@"reserved cache directory"} mutableCopy];
    for (NSString *component in componentNames) {
        NSDictionary *item = [manifest[component] isKindOfClass:NSDictionary.class] ? manifest[component] : nil;
        NSDictionary *info = [item[@"Info"] isKindOfClass:NSDictionary.class] ? item[@"Info"] : nil;
        NSString *memberName = [info[@"Path"] isKindOfClass:NSString.class] ? info[@"Path"] : nil;
        NSString *safe = IPSWRangeSafeFileName(memberName);
        if (!memberName.length || !safe) { if (error) *error = IPSWRangeError(45, [NSString stringWithFormat:@"BuildIdentity 缺少 %@ 的安全路径", component]); return nil; }
        NSString *outputKey = safe.precomposedStringWithCanonicalMapping.lowercaseString;
        NSString *oldMember = claimedNames[outputKey];
        if (oldMember && ![oldMember isEqual:memberName]) { if (error) *error = IPSWRangeError(48, @"IPSW 组件文件名冲突，已拒绝覆盖"); return nil; }
        claimedNames[outputKey] = memberName;
        NSDictionary *zipMember = IPSWZIPFindMember(archive, read, memberName, error); if (!zipMember) return nil;
        NSURL *memberURL = IPSWLocalFetchMember(archiveURL, components, zipMember, expectedDigest, canceled,
            ^(uint64_t done, uint64_t count) { if (progress) progress(component, done, count); }, error);
        if (!memberURL) return nil;
        NSFileHandle *head = [NSFileHandle fileHandleForReadingAtPath:memberURL.path]; NSData *magic = [head readDataOfLength:4]; [head closeFile];
        BOOL isAEA = magic.length == 4 && memcmp(magic.bytes, "AEA1", 4) == 0;
        BOOL personalize = [info[@"Personalize"] respondsToSelector:@selector(boolValue)] && [info[@"Personalize"] boolValue];
        if (personalize) [personalization addObject:component];
        BOOL requiresImage4 = NO; for (id value in [info[@"RestoreRequestRules"] isKindOfClass:NSArray.class] ? info[@"RestoreRequestRules"] : @[]) {
            NSDictionary *rule = [value isKindOfClass:NSDictionary.class] ? value : nil;
            NSDictionary *conditions = [rule[@"Conditions"] isKindOfClass:NSDictionary.class] ? rule[@"Conditions"] : @{};
            if ([conditions[@"ApRequiresImage4"] isEqual:@YES]) { requiresImage4 = YES; break; }
        }
        id digest = item[@"Digest"];
        NSData *expectedDigest = IPSWRangeDigestData(digest);
        if (digest && !expectedDigest) {
            if (error) *error = IPSWRangeError(44, @"本地 IPSW 的 Apple BuildManifest 组件摘要格式无效");
            return nil;
        }
        NSDictionary *verifiedEntry = @{ @"file":memberURL.lastPathComponent,
            @"bytes":zipMember[@"size"], @"zipCRC32":zipMember[@"crc"] };
        if (!IPSWRangeVerifyReceiptComponent(memberURL, verifiedEntry, expectedDigest, canceled, nil)) {
            if (error) *error = IPSWRangeError(44,
                @"本地 IPSW 组件与 Apple BuildManifest Digest 不匹配，已拒绝暂存");
            return nil;
        }
        NSString *digestText = [digest isKindOfClass:NSData.class] ? [digest base64EncodedStringWithOptions:0] : [digest isKindOfClass:NSString.class] ? digest : @"";
        NSMutableDictionary *infoOut = [@{@"member":memberName, @"file":memberURL.lastPathComponent,
            @"bytes":zipMember[@"size"], @"zipCRC32":zipMember[@"crc"],
            @"container":isAEA ? @"AEA1" : @"plain", @"needsAEAKey":@(isAEA), @"personalize":@(personalize),
            @"requiresImage4":@(requiresImage4), @"manifestDigest":digestText} mutableCopy];
        if (isAEA) {
            NSString *sidecarName = [memberURL.lastPathComponent stringByAppendingString:@".aea-metadata.json"];
            NSString *sidecarKey = sidecarName.precomposedStringWithCanonicalMapping.lowercaseString;
            NSString *previousSidecar = claimedNames[sidecarKey];
            if (previousSidecar && ![previousSidecar isEqual:memberName]) {
                if (error) *error = IPSWRangeError(48, @"AEA 元数据文件名与其他 IPSW 组件冲突"); return nil;
            }
            claimedNames[sidecarKey] = memberName;
            NSError *metadataError = nil; NSDictionary *metadata = IPSWRangeAEAMetadata(memberURL, &metadataError);
            if (!metadata) { if (error) *error = metadataError; return nil; }
            infoOut[@"aeaMetadata"] = metadata;
            NSURL *sidecarURL = [components URLByAppendingPathComponent:sidecarName];
            NSData *sidecarData = [NSJSONSerialization dataWithJSONObject:metadata options:NSJSONWritingPrettyPrinted error:error];
            if (!sidecarData || ![sidecarData writeToURL:sidecarURL options:NSDataWritingAtomic error:error]) return nil;
            infoOut[@"aeaMetadataFile"] = sidecarName;
        }
        componentFiles[component] = infoOut.copy;
    }
    NSURL *stagedManifest = [components URLByAppendingPathComponent:@"BuildManifest.plist"];
    if (!IPSWRangeInstallManifestCopy(stagedManifest, folder, manifestData, error)) return nil;
    BOOL needsAEA = NO; for (NSDictionary *item in componentFiles.allValues) needsAEA |= [item[@"needsAEAKey"] boolValue];
    NSDictionary *receipt = @{ @"schema":@1, @"stagingRevision":@(IPSWRangeStagingRevision), @"source":@"local-ipsw",
        @"profile":resolved[@"profile"] ?: @"", @"product":resolved[@"device"], @"board":resolved[@"board"],
        @"version":resolved[@"version"], @"build":resolved[@"build"], @"identity":identity[@"Info"] ?: @{},
        @"components":componentFiles, @"manifestSHA256":IPSWRangeSHA256(manifestData.bytes, manifestData.length),
        @"personalizationRequiredComponents":personalization, @"requiresAEAKeyService":@(needsAEA),
        @"appleBootAuthorizationVerified":@NO, @"bootable":@NO,
        @"reason":@"已从本地 IPSW 按 BuildManifest 校验并暂存原始组件；AEA 解密、个性化、UEFI/DarwinBoot、Apple 根验证和 SpringBoard 启动仍未完成。" };
    NSData *receiptData = [NSJSONSerialization dataWithJSONObject:receipt options:NSJSONWritingPrettyPrinted error:error];
    if (!receiptData || ![receiptData writeToURL:[folder URLByAppendingPathComponent:@"modern-components.json"] options:NSDataWritingAtomic error:error]) return nil;
    return receipt;
}
