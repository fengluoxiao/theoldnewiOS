// GPL-2.0-or-later. Generic component plan shared by modern IPSW profiles.
// These are raw Apple IPSW inputs; their presence does not authorize a launch.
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

static const NSString * const IPSWCompactLinuxComponentPlan = @"compact-linux-exact-three";

static NSArray<NSString *> *IPSWCompactLinuxRequiredComponents(void) {
    return @[@"DeviceTree", @"Cryptex1,SystemOS", @"OS"];
}

static BOOL IPSWUsesExactComponentPlan(NSDictionary *record) {
    return [record[@"componentPlan"] isEqual:IPSWCompactLinuxComponentPlan];
}

static NSString *IPSWRequiredComponentsSummary(NSDictionary *record) {
    NSArray *components = IPSWRequiredComponents(record);
    return components.count ? [components componentsJoinedByString:@", " ] : @"旧版设备按本机 preparer 选择恢复组件";
}

static NSArray<NSString *> *IPSWComponentsForIdentity(NSArray<NSString *> *required, NSDictionary *manifest) {
    // Keep the catalog requirements, and also include common boot, board
    // processor firmware, and signed volume metadata when this identity
    // provides them. Older cached plans listed only six runtime components;
    // AOP/AVE are part of the runtime firmware inventory on boards such as
    // j120ap, even though their absence must not make a receipt bootable.
    NSMutableOrderedSet<NSString *> *result = [NSMutableOrderedSet orderedSetWithArray:required];
    for (NSString *component in @[@"iBoot", @"LLB", @"iBSS", @"iBEC", @"SEP", @"AOP", @"AVE",
        @"Ap,SystemVolumeCanonicalMetadata", @"SystemVolume", @"Cryptex1,SystemVolume",
        @"Cryptex1,AppOS", @"Cryptex1,AppTrustCache", @"Cryptex1,AppVolume"])
        if (manifest[component]) [result addObject:component];
    return result.array;
}

static NSArray<NSString *> *IPSWComponentsForComponentPlan(NSDictionary *record,
                                                           NSArray<NSString *> *required,
                                                           NSDictionary *manifest) {
    if (IPSWUsesExactComponentPlan(record)) return required;
    return IPSWComponentsForIdentity(required, manifest);
}
