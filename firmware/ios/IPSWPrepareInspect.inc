// GPL-2.0-or-later. Read only the extracted restore identity; this does not prepare or boot a guest.
#import "FirmwareProfiles.inc"

static NSString *PublicN42KeySummary(NSString *build) {
    NSURL *url = [NSBundle.mainBundle URLForResource:@"FirmwareKeysN42" withExtension:@"json"];
    NSData *data = url ? [NSData dataWithContentsOfURL:url] : nil;
    NSDictionary *root = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    NSDictionary *entry = [root[@"entries"] isKindOfClass:NSDictionary.class] ?
        root[@"entries"][[NSString stringWithFormat:@"iPhone5,2 %@", build]] : nil;
    NSDictionary *keys = [entry[@"keys"] isKindOfClass:NSDictionary.class] ? entry[@"keys"] : nil;
    if (!keys || keys.count != 17) return @"无内置公开密钥条目";
    NSDictionary *rootfs = [keys[@"rootfs"] isKindOfClass:NSDictionary.class] ? keys[@"rootfs"] : nil;
    BOOL rootfsOK = rootfs.count == 1 && [rootfs[@"iv"] isKindOfClass:NSString.class] &&
        [rootfs[@"iv"] length] == 72;
    NSUInteger ap = 0;
    for (NSString *name in keys) {
        if ([name isEqual:@"rootfs"]) continue;
        NSDictionary *item = keys[name];
        if ([item isKindOfClass:NSDictionary.class] && item.count == 2 &&
            [item[@"key"] isKindOfClass:NSString.class] && [item[@"iv"] isKindOfClass:NSString.class] &&
            [item[@"key"] length] == 64 && [item[@"iv"] length] == 32) ap++;
    }
    if (ap != 16 || !rootfsOK) return @"公开密钥条目格式不完整";
    return @"AP 16/16；RootFS VFDecrypt 36 字节；Baseband Mav5 需单独恢复";
}

static NSDictionary *IPSWPreparationSummary(NSDictionary *record, NSError **error) {
    NSURL *extracted = [record[@"folder"] URLByAppendingPathComponent:@"extracted" isDirectory:YES];
    NSMutableDictionary *result = [NSMutableDictionary dictionary];
    NSError *lastError = nil;
    for (NSString *name in @[@"BuildManifest.plist", @"Restore.plist"]) {
        NSURL *url = [extracted URLByAppendingPathComponent:name];
        NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:url.path error:nil];
        if (!attributes || [attributes[NSFileSize] unsignedLongLongValue] > 16 * 1024 * 1024) continue;
        NSError *readError = nil;
        NSData *data = [NSData dataWithContentsOfURL:url options:0 error:&readError];
        id value = data ? [NSPropertyListSerialization propertyListWithData:data options:NSPropertyListImmutable format:nil error:&readError] : nil;
        if (![value isKindOfClass:NSDictionary.class]) {
            lastError = readError ?: [NSError errorWithDomain:@"IPSWPreparation" code:1 userInfo:
                @{NSLocalizedDescriptionKey:[NSString stringWithFormat:@"%@ 不是有效的属性列表", name]}];
            continue;
        }
        result[[name isEqual:@"BuildManifest.plist"] ? @"build" : @"restore"] = value;
    }
    NSDictionary *build = result[@"build"], *restore = result[@"restore"];
    if (!build && !restore) {
        if (error) *error = lastError ?: [NSError errorWithDomain:@"IPSWPreparation" code:2 userInfo:
            @{NSLocalizedDescriptionKey:@"解压目录中找不到可读取的 BuildManifest.plist 或 Restore.plist"}];
        return nil;
    }
    NSMutableSet *boards = [NSMutableSet set], *boardConfigs = [NSMutableSet set];
    id identities = build[@"BuildIdentities"];
    for (id candidate in [identities isKindOfClass:NSArray.class] ? identities : @[]) {
        if (![candidate isKindOfClass:NSDictionary.class]) continue;
        NSDictionary *identity = candidate;
        NSDictionary *info = [identity[@"Info"] isKindOfClass:NSDictionary.class] ? identity[@"Info"] : @{};
        id deviceClass = info[@"DeviceClass"] ?: @"", boardConfig = info[@"BoardConfig"] ?: @"";
        for (id value in @[deviceClass, boardConfig])
            if ([value isKindOfClass:NSString.class] && [value length]) [boards addObject:value];
        if ([boardConfig isKindOfClass:NSString.class] && [boardConfig length]) [boardConfigs addObject:boardConfig];
    }
    NSMutableArray *products = [NSMutableArray array];
    for (NSDictionary *manifest in @[build ?: @{}, restore ?: @{}]) {
        id supported = manifest[@"SupportedProductTypes"];
        for (id value in [supported isKindOfClass:NSArray.class] ? supported : @[])
            if ([value isKindOfClass:NSString.class] && ![products containsObject:value]) [products addObject:value];
    }
    id deviceMap = restore[@"DeviceMap"];
    id firstMap = [deviceMap isKindOfClass:NSArray.class] ? [deviceMap firstObject] : nil;
    NSNumber *epoch = [firstMap isKindOfClass:NSDictionary.class] ? firstMap[@"SCEP"] : nil;
    id versionValue = build[@"ProductVersion"] ?: restore[@"ProductVersion"] ?: record[@"version"];
    id buildValue = build[@"ProductBuildVersion"] ?: restore[@"ProductBuildVersion"] ?: record[@"build"];
    NSString *version = [versionValue isKindOfClass:NSString.class] ? versionValue : @"未知";
    NSString *buildNumber = [buildValue isKindOfClass:NSString.class] ? buildValue : @"未知";
    id fallbackProduct = [record[@"device"] isKindOfClass:NSString.class] ? record[@"device"] : @"清单未声明";
    NSString *epochText = [epoch isKindOfClass:NSNumber.class] ? epoch.stringValue : @"清单未声明";
    NSMutableArray<NSString *> *targets = [NSMutableArray array];
    for (NSString *board in [boardConfigs.allObjects sortedArrayUsingSelector:@selector(compare:)]) {
        NSDictionary *profile = FirmwareBoardProfileForBoardConfig(board);
        if (profile) [targets addObject:[NSString stringWithFormat:@"%@ · %@ (%@)", profile[@"name"], profile[@"machine"], profile[@"recipe"]]];
        else [targets addObject:[NSString stringWithFormat:@"%@ · 未接入机型", board]];
    }
    NSString *publicKeys = [boards containsObject:@"n42ap"] ? PublicN42KeySummary(buildNumber) : @"当前板号没有内置公开密钥条目";
    return @{ @"version":version, @"build":buildNumber,
        @"product":products.count ? [products componentsJoinedByString:@"、"] : fallbackProduct,
        @"boards":boards.count ? [[boards.allObjects sortedArrayUsingSelector:@selector(compare:)] componentsJoinedByString:@"、"] : @"清单未声明",
        @"target":targets.count ? [targets componentsJoinedByString:@"、"] : @"未识别板号",
        @"identityCount":@([identities isKindOfClass:NSArray.class] ? [identities count] : 0),
        @"publicKeys":publicKeys,
        @"nandEpoch":epochText };
}
