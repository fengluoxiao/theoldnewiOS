// GPL-2.0-or-later. Reads restore identity and cross-checks public keys; never boots or decrypts a guest.
#import "FirmwareProfiles.inc"
#import "FirmwareKeyCoverage.inc"
#import "IPSWRequiredComponents.inc"

static id IPSWReadPreparationPlist(NSURL *url, NSError **error) {
    NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:url.path error:nil];
    if (!attributes || ![attributes[NSFileType] isEqual:NSFileTypeRegular] ||
        [attributes[NSFileSize] unsignedLongLongValue] == 0 ||
        [attributes[NSFileSize] unsignedLongLongValue] > 16 * 1024 * 1024) {
        if (error) *error = [NSError errorWithDomain:@"IPSWPreparation" code:1 userInfo:
            @{NSLocalizedDescriptionKey:[NSString stringWithFormat:@"%@ 不是可读取的属性列表", url.lastPathComponent]}];
        return nil;
    }
    NSError *readError = nil;
    NSData *data = [NSData dataWithContentsOfURL:url options:0 error:&readError];
    id value = data ? [NSPropertyListSerialization propertyListWithData:data options:NSPropertyListImmutable
        format:nil error:&readError] : nil;
    if (![value isKindOfClass:NSDictionary.class]) {
        if (error) *error = readError ?: [NSError errorWithDomain:@"IPSWPreparation" code:1 userInfo:
            @{NSLocalizedDescriptionKey:[NSString stringWithFormat:@"%@ 不是有效的属性列表", url.lastPathComponent]}];
        return nil;
    }
    return value;
}

static NSDictionary *IPSWPreparationSummary(NSDictionary *record, NSError **error) {
    NSURL *extracted = [record[@"folder"] URLByAppendingPathComponent:@"extracted" isDirectory:YES];
    NSURL *components = [record[@"folder"] URLByAppendingPathComponent:@"components" isDirectory:YES];
    NSMutableDictionary *result = [NSMutableDictionary dictionary];
    NSError *lastError = nil;
    NSMutableArray<NSURL *> *buildCandidates = [NSMutableArray array];
    if (extracted) [buildCandidates addObject:extracted];
    if (components) [buildCandidates addObject:components];
    for (NSURL *directory in buildCandidates) {
        NSURL *url = [directory URLByAppendingPathComponent:@"BuildManifest.plist"];
        NSError *readError = nil;
        id value = IPSWReadPreparationPlist(url, &readError);
        if (value) { result[@"build"] = value; lastError = nil; break; }
        lastError = readError;
    }
    NSError *restoreError = nil;
    id restoreValue = IPSWReadPreparationPlist([extracted URLByAppendingPathComponent:@"Restore.plist"], &restoreError);
    if (restoreValue) {
        result[@"restore"] = restoreValue;
        lastError = nil;
    } else if (!result[@"build"] && restoreError) {
        lastError = restoreError;
    }
    NSDictionary *build = result[@"build"], *restore = result[@"restore"];
    if (!build && !restore) {
        if (error) *error = lastError ?: [NSError errorWithDomain:@"IPSWPreparation" code:2 userInfo:
            @{NSLocalizedDescriptionKey:@"找不到可读取的 BuildManifest.plist（extracted 或 components）或 Restore.plist"}];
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
        NSString *resolvedBoard = ([boardConfig isKindOfClass:NSString.class] && [boardConfig length]) ? boardConfig :
            (([deviceClass isKindOfClass:NSString.class] && [deviceClass length]) ? deviceClass : nil);
        if (resolvedBoard.length) {
            NSString *normalized = [[resolvedBoard stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet] lowercaseString];
            if (normalized.length) [boardConfigs addObject:normalized];
        }
    }
    NSMutableArray *products = [NSMutableArray array];
    for (NSDictionary *manifest in @[build ?: @{}, restore ?: @{}]) {
        id supported = manifest[@"SupportedProductTypes"];
        for (id value in [supported isKindOfClass:NSArray.class] ? supported : @[])
            if ([value isKindOfClass:NSString.class] && ![products containsObject:value]) [products addObject:value];
    }
    id deviceMap = restore[@"DeviceMap"];
    for (id map in [deviceMap isKindOfClass:NSArray.class] ? deviceMap : @[]) {
        if (![map isKindOfClass:NSDictionary.class]) continue;
        id config=map[@"BoardConfig"];
        if ([config isKindOfClass:NSString.class] && [config length]) {
            [boards addObject:[config lowercaseString]];[boardConfigs addObject:[config lowercaseString]];
        }
    }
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
    NSString *product = products.firstObject ?: ([fallbackProduct isKindOfClass:NSString.class] ? fallbackProduct : @"清单未声明");
    NSArray *eraseIdentities = [identities isKindOfClass:NSArray.class] ? [identities filteredArrayUsingPredicate:
        [NSPredicate predicateWithBlock:^BOOL(id value, NSDictionary *bindings) {
            if (![value isKindOfClass:NSDictionary.class]) return NO;
            NSDictionary *info = [value[@"Info"] isKindOfClass:NSDictionary.class] ? value[@"Info"] : @{};
            id deviceClass = info[@"DeviceClass"];
            NSString *normalizedClass = [deviceClass isKindOfClass:NSString.class] ? [deviceClass lowercaseString] : @"";
            return [normalizedClass isEqual:@"n42ap"] && [info[@"RestoreBehavior"] isEqual:@"Erase"];
        }]] : @[];
    NSDictionary *keyCoverage = nil;
    NSString *keySummary = nil;
    if ([boardConfigs containsObject:@"n42ap"]) {
        NSURL *keyURL = [NSBundle.mainBundle URLForResource:@"FirmwareKeysN42" withExtension:@"json"];
        NSData *keyData = keyURL ? [NSData dataWithContentsOfURL:keyURL] : nil;
        NSDictionary *keyRoot = keyData ? [NSJSONSerialization JSONObjectWithData:keyData options:0 error:nil] : nil;
        NSString *keyEntryName = [NSString stringWithFormat:@"%@ %@", product, buildNumber];
        NSDictionary *keyRecord = [keyRoot[@"entries"] isKindOfClass:NSDictionary.class] ? keyRoot[@"entries"][keyEntryName] : nil;
        NSDictionary *publicKeys = [keyRecord[@"keys"] isKindOfClass:NSDictionary.class] ? keyRecord[@"keys"] : nil;
        keyCoverage = IPSWN42KeyCoverage(eraseIdentities.firstObject, buildNumber, publicKeys);
        keySummary = [NSString stringWithFormat:@"%@；AP %@/%@；RootFS %@；Baseband %@",
            keyCoverage[@"status"], keyCoverage[@"apCovered"], keyCoverage[@"apRequired"], keyCoverage[@"rootfs"], keyCoverage[@"baseband"]];
    } else {
        NSString *boardText = boardConfigs.count ? [[boardConfigs.allObjects sortedArrayUsingSelector:@selector(compare:)] componentsJoinedByString:@"、"] : @"未知板号";
        NSString *status = [NSString stringWithFormat:@"仅 n42ap 提供内置公开密钥覆盖检查（当前板号：%@）", boardText];
        keyCoverage = @{ @"status":status, @"apCovered":@0, @"apRequired":@0,
            @"rootfs":@"不适用", @"baseband":@"不适用", @"matchedComponents":@[], @"missingComponents":@[], @"duplicateAliases":@[] };
        keySummary = status;
    }
    NSArray *requiredComponents = IPSWRequiredComponents(record);
    return @{ @"version":version, @"build":buildNumber,
        @"product":products.count ? [products componentsJoinedByString:@"、"] : product,
        @"boards":boards.count ? [[boards.allObjects sortedArrayUsingSelector:@selector(compare:)] componentsJoinedByString:@"、"] : @"清单未声明",
        @"target":targets.count ? [targets componentsJoinedByString:@"、"] : @"未识别板号",
        @"identityCount":@([identities isKindOfClass:NSArray.class] ? [identities count] : 0),
        @"publicKeys":keySummary, @"keyCoverage":keyCoverage,
        @"nandEpoch":epochText,
        @"components":requiredComponents.count ? [requiredComponents componentsJoinedByString:@", " ] : IPSWRequiredComponentsSummary(record) };
}
