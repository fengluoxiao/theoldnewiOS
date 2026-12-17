// GPL-2.0-or-later. Board-level routes shared by IPSW inspection and QEMU admission.
// Firmware versions select components through their manifests; the board chooses
// the hardware recipe and boot format.
#ifndef ONFW_FIRMWARE_PROFILES_INC
#define ONFW_FIRMWARE_PROFILES_INC

static NSDictionary *FirmwareBoardProfileForBoardConfig(NSString *board) {
    static NSDictionary *profiles;
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        profiles = @{
            @"n72ap": @{@"board": @"n72ap", @"machine": @"iPod-Touch", @"name": @"iPod touch 2G",
                @"recipe": @"n72", @"boot": @"iboot", @"requiredFiles": @[@"bootrom", @"nor", @"nand"],
                @"allowedFiles": @[@"bootrom", @"nor", @"nand", @"iboot", @"gidBlobs"], @"mutableNAND": @YES,
                @"bootArgs": @"serial=3 debug=0x8 amfi_allow_any_signature=1 cs_enforcement_disable=1"},
            @"n88ap": @{@"board": @"n88ap", @"machine": @"n88", @"name": @"iPhone 3GS",
                @"recipe": @"k48", @"boot": @"kboot", @"requiredFiles": @[@"kboot", @"nor", @"nand"],
                @"allowedFiles": @[@"kboot", @"nor", @"nand"]},
            @"n90ap": @{@"board": @"n90ap", @"machine": @"iPhone-4", @"name": @"iPhone 4",
                @"recipe": @"k48", @"boot": @"kboot", @"requiredFiles": @[@"kboot", @"nor", @"nand"],
                @"allowedFiles": @[@"kboot", @"nor", @"nand"]},
            @"n42ap": @{@"board": @"n42ap", @"machine": @"iPhone-5", @"name": @"iPhone 5",
                @"recipe": @"n42", @"boot": @"kboot", @"requiredFiles": @[@"kboot", @"nand"],
                @"allowedFiles": @[@"kboot", @"nand"]}
        };
    });
    if (![board isKindOfClass:NSString.class]) return nil;
    NSString *normalized = [[board stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet] lowercaseString];
    return normalized.length ? profiles[normalized] : nil;
}

static NSDictionary *FirmwareTargetProfile(NSDictionary *manifest, NSError **error) {
    id boardValue = manifest[@"board"];
    id machineValue = manifest[@"machine"];
    // Keep already imported format-1 n72 packages bootable without rewriting them.
    NSString *board = [boardValue isKindOfClass:NSString.class] ? boardValue :
        ([machineValue isEqual:@"iPod-Touch"] ? @"n72ap" : nil);
    NSDictionary *profile = FirmwareBoardProfileForBoardConfig(board);
    if (!profile || ![machineValue isKindOfClass:NSString.class] || ![machineValue isEqual:profile[@"machine"]]) {
        if (error) *error = Failure(@"固件板号与设备机型不匹配，或当前没有对应的 QEMU 板级配置");
        return nil;
    }
    return profile;
}

#endif
