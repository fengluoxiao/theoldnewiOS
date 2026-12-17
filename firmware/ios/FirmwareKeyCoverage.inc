// GPL-2.0-or-later. Public IPSW key coverage only; no component is decrypted here.
#import <Foundation/Foundation.h>
#import <dispatch/dispatch.h>

static NSString *IPSWComponentKeyName(NSString *component) {
    static NSDictionary<NSString *, NSString *> *aliases;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        aliases = @{ @"restorelogo":@"applelogo", @"batteryplugin":@"glyphplugin",
            @"os":@"rootfs", @"basebandfirmware":@"mav5",
            @"restoredevicetree":@"devicetree", @"restorekernelcache":@"kernelcache",
            @"restorellb":@"llb", @"restoreibec":@"ibec", @"restoreibss":@"ibss",
            @"restoreiboot":@"iboot", @"restorerecoveryramdisk":@"restoreramdisk",
            @"updatesoftware":@"updateramdisk" };
    });
    NSString *lower = component.lowercaseString;
    return aliases[lower] ?: lower;
}

static BOOL IPSWHexStringOfLength(id value, NSUInteger length) {
    if (![value isKindOfClass:NSString.class] || [value length] != length) return NO;
    NSCharacterSet *nonHex = [[NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdefABCDEF"] invertedSet];
    return [value rangeOfCharacterFromSet:nonHex].location == NSNotFound;
}

static NSDictionary *IPSWN42KeyCoverage(NSDictionary *identity, NSString *buildNumber, NSDictionary *keys) {
    if (![identity isKindOfClass:NSDictionary.class])
        return @{ @"status":@"BuildManifest 中没有 n42ap Erase identity", @"apCovered":@0,
            @"apRequired":@0, @"rootfs":@"未知", @"baseband":@"未检查", @"matchedComponents":@[], @"missingComponents":@[], @"duplicateAliases":@[] };
    NSDictionary *info = [identity[@"Info"] isKindOfClass:NSDictionary.class] ? identity[@"Info"] : @{};
    if (![info[@"DeviceClass"] isEqual:@"n42ap"] || ![info[@"RestoreBehavior"] isEqual:@"Erase"])
        return @{ @"status":@"BuildManifest identity 与 n42ap Erase 不符", @"apCovered":@0,
            @"apRequired":@0, @"rootfs":@"未知", @"baseband":@"未检查", @"matchedComponents":@[], @"missingComponents":@[], @"duplicateAliases":@[] };
    if (![@[@"11D257", @"12H321", @"13G36"] containsObject:buildNumber] || ![keys isKindOfClass:NSDictionary.class])
        return @{ @"status":@"此版本没有内置的 n42ap 公开密钥集", @"apCovered":@0,
            @"apRequired":@0, @"rootfs":@"未知", @"baseband":@"未检查", @"matchedComponents":@[], @"missingComponents":@[], @"duplicateAliases":@[] };

    NSDictionary *manifest = [identity[@"Manifest"] isKindOfClass:NSDictionary.class] ? identity[@"Manifest"] : @{};
    NSMutableDictionary<NSString *, NSDictionary *> *unique = [NSMutableDictionary dictionary];
    NSMutableSet<NSString *> *baseband = [NSMutableSet set];
    NSMutableArray *duplicates = [NSMutableArray array];
    for (NSString *component in manifest) {
        id value = manifest[component];
        if (![value isKindOfClass:NSDictionary.class]) continue;
        NSDictionary *componentInfo = [value[@"Info"] isKindOfClass:NSDictionary.class] ? value[@"Info"] : @{};
        NSString *path = [componentInfo[@"Path"] isKindOfClass:NSString.class] ? componentInfo[@"Path"] : nil;
        if (!path.length) continue;
        NSString *name = IPSWComponentKeyName(component);
        if ([component.lowercaseString hasPrefix:@"baseband"] || [name hasPrefix:@"baseband"] ||
            [path.lastPathComponent.lowercaseString hasSuffix:@".bbfw"]) {
            [baseband addObject:path.lastPathComponent]; continue;
        }
        if ([name isEqual:@"rootfs"]) continue;
        // Include each unique AP component even when its public key is absent. Missing keys
        // remain in the denominator so the UI cannot overstate coverage.
        NSDictionary *record = @{ @"component":component, @"filename":path.lastPathComponent };
        NSDictionary *previous = unique[name];
        if (previous) {
            [duplicates addObject:@{ @"key":name, @"first":previous, @"duplicate":record }];
            // Restore* entries are aliases for the same boot component and normally have the
            // same file. Different payload paths are ambiguous and must be covered as separate
            // required artifacts rather than silently overwritten.
            if (![previous[@"filename"] isEqual:record[@"filename"]]) {
                NSString *distinctName = [NSString stringWithFormat:@"%@#%@", name, component.lowercaseString];
                while (unique[distinctName]) distinctName = [distinctName stringByAppendingString:@"_"];
                unique[distinctName] = record;
            }
        } else unique[name] = record;
    }

    NSUInteger apRequired = unique.count, apCovered = 0;
    NSMutableArray *matched = [NSMutableArray array], *missing = [NSMutableArray array];
    for (NSString *name in unique) {
        NSDictionary *value = keys[name];
        NSDictionary *record = unique[name];
        BOOL valid = [value isKindOfClass:NSDictionary.class] &&
            IPSWHexStringOfLength(value[@"key"], 64) && IPSWHexStringOfLength(value[@"iv"], 32);
        if (valid) { apCovered++; [matched addObject:record]; }
        else [missing addObject:record];
    }
    NSDictionary *rootfs = [keys[@"rootfs"] isKindOfClass:NSDictionary.class] ? keys[@"rootfs"] : @{};
    id rootfsKey = rootfs[@"iv"];
    BOOL rootfsOK = IPSWHexStringOfLength(rootfsKey, 72);
    NSMutableArray *mav5 = [NSMutableArray array];
    for (NSString *name in baseband) if ([name hasPrefix:@"Mav5-"]) [mav5 addObject:name];
    NSString *basebandStatus = mav5.count == 1 ?
        [NSString stringWithFormat:@"检测到 %@，格式仍需恢复校验", mav5.firstObject] : @"缺少唯一的 Mav5 BasebandFirmware";
    BOOL complete = apRequired > 0 && apCovered == apRequired && rootfsOK;
    return @{ @"status":complete ? @"AP/RootFS key 覆盖检查通过" : @"存在 AP/RootFS key 缺口",
        @"apCovered":@(apCovered), @"apRequired":@(apRequired),
        @"rootfs":rootfsOK ? @"VFDecrypt 36 字节密钥已提供" : @"缺少 VFDecrypt 密钥",
        @"baseband":basebandStatus, @"matchedComponents":matched, @"missingComponents":missing,
        @"duplicateAliases":duplicates };
}
