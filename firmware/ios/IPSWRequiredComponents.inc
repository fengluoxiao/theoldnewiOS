// GPL-2.0-or-later. Generic component plan shared by modern IPSW profiles.
// This describes the members needed by the UniXNU-style preparation path; it
// does not claim that downloading them creates a bootable system.
static NSArray<NSString *> *IPSWRequiredComponents(NSDictionary *record) {
    id declared = record[@"components"];
    if ([declared isKindOfClass:NSArray.class] && [declared count]) {
        NSMutableArray *result = [NSMutableArray array];
        for (id value in declared)
            if ([value isKindOfClass:NSString.class] && [value length] && ![result containsObject:value])
                [result addObject:value];
        if (result.count) return result;
    }
    NSString *version = [record[@"version"] isKindOfClass:NSString.class] ? record[@"version"] : @"";
    if (version.doubleValue >= 17.0)
        return @[@"KernelCache", @"DeviceTree", @"StaticTrustCache",
                 @"Cryptex1,SystemTrustCache", @"OS", @"Cryptex1,SystemOS"];
    return @[];
}

static NSString *IPSWRequiredComponentsSummary(NSDictionary *record) {
    NSArray *components = IPSWRequiredComponents(record);
    return components.count ? [components componentsJoinedByString:@", " ] : @"旧版设备按本机 preparer 选择恢复组件";
}
