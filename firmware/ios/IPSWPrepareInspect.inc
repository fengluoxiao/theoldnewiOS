// GPL-2.0-or-later. Read only the extracted restore identity; this does not prepare or boot a guest.
#import "FirmwareProfiles.inc"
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
    return @{ @"version":version, @"build":buildNumber,
        @"product":products.count ? [products componentsJoinedByString:@"、"] : fallbackProduct,
        @"boards":boards.count ? [[boards.allObjects sortedArrayUsingSelector:@selector(compare:)] componentsJoinedByString:@"、"] : @"清单未声明",
        @"target":targets.count ? [targets componentsJoinedByString:@"、"] : @"未识别板号",
        @"identityCount":@([identities isKindOfClass:NSArray.class] ? [identities count] : 0),
        @"nandEpoch":epochText };
}
