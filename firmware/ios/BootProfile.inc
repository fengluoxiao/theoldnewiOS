// GPL-2.0-or-later. Typed preparation metadata -> guest boot configuration.
// These are guest kernel parameters; no host permissions or guest instructions
// are changed here. Existing imported instances are resolved without rewriting.
#import "FirmwareProfiles.inc"

// BootProfile is also compiled by the standalone Foundation contract test,
// where NAND validation is included after this file. Keep the shared
// declaration here so either include order remains valid under C99.
static BOOL ValidateNANDStoreShape(NSURL *root, NSString *relative,
                                   NSString *board, NSError **error);

static BOOL ValidIMEI(id value) {
    if (![value isKindOfClass:NSString.class] || [value length] != 15) return NO;
    return [value rangeOfCharacterFromSet:[[NSCharacterSet characterSetWithCharactersInString:@"0123456789"] invertedSet]].location == NSNotFound;
}

static BOOL ValidMachineOptions(id value, NSDictionary *profile, NSError **error) {
    if (!value) return YES;
    if (![value isKindOfClass:NSDictionary.class]) {
        if (error) *error = Failure(@"machineOptions 必须为对象");
        return NO;
    }
    NSString *board = profile[@"board"];
    NSSet *allowed = ([board isEqual:@"n88ap"] || [board isEqual:@"n90ap"]) ? [NSSet setWithArray:@[@"imei", @"rtc-epoch", @"die-id", @"wifi-mac", @"imsi", @"iccid"]] :
        [board isEqual:@"n42ap"] ? [NSSet setWithArray:@[@"imei", @"ppn", @"camera", @"quiet-boot"]] :
        [NSSet set];
    for (id key in value) {
        id item = value[key];
        BOOL valid = [allowed containsObject:key] && [item isKindOfClass:NSString.class];
        if (valid && [key isEqual:@"imei"]) valid = ValidIMEI(item);
        else if (valid && [key isEqual:@"rtc-epoch"]) {
            NSCharacterSet *digits = [NSCharacterSet characterSetWithCharactersInString:@"0123456789"];
            valid = [item length] > 0 && [item rangeOfCharacterFromSet:[digits invertedSet]].location == NSNotFound;
        } else if (valid && [key isEqual:@"die-id"]) {
            NSRegularExpression *expression = [NSRegularExpression regularExpressionWithPattern:@"^0x[0-9a-fA-F]{8}:0x[0-9a-fA-F]{8}$" options:0 error:nil];
            valid = [expression numberOfMatchesInString:item options:0 range:NSMakeRange(0, [item length])] == 1;
            if (valid) {
                NSScanner *scanner = [NSScanner scannerWithString:item];
                unsigned long long word2 = 0, word3 = 0;
                valid = [scanner scanHexLongLong:&word2] && [scanner scanString:@":" intoString:nil] &&
                    [scanner scanHexLongLong:&word3] && scanner.isAtEnd && (word2 || word3);
            }
        } else if (valid && [key isEqual:@"wifi-mac"]) {
            NSRegularExpression *mac = [NSRegularExpression regularExpressionWithPattern:@"^[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}$" options:0 error:nil];
            valid = [mac numberOfMatchesInString:item options:0 range:NSMakeRange(0,[item length])] == 1;
        } else if (valid && ([key isEqual:@"imsi"] || [key isEqual:@"iccid"])) {
            NSCharacterSet *digits = [NSCharacterSet characterSetWithCharactersInString:@"0123456789"];
            valid = [item length] >= 14 && [item length] <= 22 && [item rangeOfCharacterFromSet:digits.invertedSet].location == NSNotFound;
        } else if (valid && ([key isEqual:@"ppn"] || [key isEqual:@"camera"] || [key isEqual:@"quiet-boot"])) {
            valid = [@[@"on", @"off"] containsObject:item];
        }
        if (!valid) {
            if (error) *error = Failure(@"设备 machineOptions 含未知键或无效值");
            return NO;
        }
    }
    if ([board isEqual:@"n42ap"] && value[@"ppn"] && ![value[@"ppn"] isEqual:@"on"]) {
        if (error) *error = Failure(@"iPhone 5 准备镜像必须声明 PPN NAND 模式");
        return NO;
    }
    return YES;
}

static BOOL ValidBootArguments(id value) {
    if (![value isKindOfClass:NSString.class]) return NO;
    NSArray<NSString *> *arguments = [(NSString *)value componentsSeparatedByCharactersInSet:
        NSCharacterSet.whitespaceAndNewlineCharacterSet];
    for (NSString *argument in arguments) {
        if ([argument isEqual:@"amfi_allow_any_signature=1"] ||
            [argument isEqual:@"cs_enforcement_disable=1"]) return NO;
    }
    NSData *bytes = [value dataUsingEncoding:NSASCIIStringEncoding allowLossyConversion:NO];
    if (!bytes) return NO;
    const unsigned char *p = bytes.bytes;
    NSUInteger length = 0;
    for (NSUInteger i = 0; i < bytes.length; i++) {
        if (p[i] < 32 || p[i] > 126) return NO;
        // The upstream iBoot formatter doubles '%' before its 256-byte buffer.
        length += p[i] == '%' ? 2 : 1;
        if (length >= 256) return NO;
    }
    return YES;
}

static BOOL ValidN72BootArgumentToken(id value) {
    if (![value isKindOfClass:NSString.class] || ![(NSString *)value length]) return NO;
    NSArray<NSString *> *parts = [(NSString *)value componentsSeparatedByCharactersInSet:
        NSCharacterSet.whitespaceAndNewlineCharacterSet];
    for (NSString *part in parts) {
        if ([part isEqual:@"amfi_allow_any_signature=1"] ||
            [part isEqual:@"cs_enforcement_disable=1"]) return NO;
    }
    NSData *bytes = [(NSString *)value dataUsingEncoding:NSASCIIStringEncoding
                                      allowLossyConversion:NO];
    if (!bytes) return NO;
    const unsigned char *p = bytes.bytes;
    for (NSUInteger i = 0; i < bytes.length; i++)
        if (p[i] < 32 || p[i] > 126) return NO;
    return YES;
}

// n72 iBoot has a small formatted boot-argument buffer.  Imported preparation
// records can contain diagnostic arguments from the host preparer, and
// rejecting the whole device in that case leaves an otherwise valid NAND
// image unusable.  Keep the two arguments needed by the direct-iBoot path and
// retain optional arguments in order until the real iBoot limit is reached.
// Invalid tokens are still rejected; only valid optional tokens that cannot
// fit are dropped.
static NSString *CompactN72BootArguments(NSArray<NSString *> *requested,
                                         NSUInteger *dropped, NSError **error) {
    NSMutableArray<NSString *> *kept = [NSMutableArray arrayWithObjects:
        @"serial=3", @"debug=0x8", nil];
    NSMutableSet<NSString *> *seen = [NSMutableSet setWithArray:kept];
    NSUInteger omitted = 0;
    for (id value in requested ?: @[]) {
        if (![value isKindOfClass:NSString.class] || ![(NSString *)value length] ||
            [value rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound ||
            !ValidN72BootArgumentToken(value)) {
            if (error) *error = Failure(@"n72 启动参数清单无效");
            return nil;
        }
        NSString *argument = (NSString *)value;
        if ([seen containsObject:argument]) continue;
        NSMutableArray *candidate = [kept mutableCopy];
        [candidate addObject:argument];
        NSString *joined = [candidate componentsJoinedByString:@" "];
        if (ValidBootArguments(joined)) {
            [kept addObject:argument];
            [seen addObject:argument];
        } else {
            omitted++;
        }
    }
    if (dropped) *dropped = omitted;
    return [kept componentsJoinedByString:@" "].copy;
}

static BOOL ValidMachineMAC(id value) {
    if (![value isKindOfClass:NSString.class] || [value length] != 17) return NO;
    for (NSUInteger i = 0; i < 17; i++) {
        unichar c = [value characterAtIndex:i];
        if (i % 3 == 2 ? c != ':' : !((c >= '0' && c <= '9') ||
            (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))) return NO;
    }
    return YES;
}

static NSString *MachineEscape(NSString *value) {
    return [value stringByReplacingOccurrencesOfString:@"," withString:@",,"];
}

static NSURL *FirmwareWritableNOR(NSURL *folder, NSDictionary *manifest, NSError **error) {
    NSFileManager *fm = NSFileManager.defaultManager;
    NSURL *base = Component(folder, manifest[@"files"][@"nor"], NO, error);
    if (!base) return nil;
    // Keep the prepared NOR image as an immutable boot source. QEMU requires
    // nor-rw to name a distinct existing file; every board, including n72ap,
    // gets the same persistent runtime copy across shutdown/relaunch.
    NSDictionary *baseAttributes=[fm attributesOfItemAtPath:base.path error:error];
    if(!baseAttributes || [baseAttributes[NSFileSize] unsignedLongLongValue]!=1048576) {
        if(error && !*error)*error=Failure(@"NOR 必须为 1 MiB");
        return nil;
    }
    NSString *directory = @".firmware-runtime";
    NSURL *state = [folder URLByAppendingPathComponent:directory isDirectory:YES];
    if (![fm fileExistsAtPath:state.path] &&
        ![fm createDirectoryAtURL:state withIntermediateDirectories:NO attributes:nil error:error]) return nil;
    state = Component(folder, directory, YES, error);
    if (!state) return nil;
    NSString *relative = [directory stringByAppendingPathComponent:@"nor.bin"];
    NSURL *live = [folder URLByAppendingPathComponent:relative];
    if ([base.path isEqual:live.path]) { *error = Failure(@"NOR 原件和运行副本不能相同"); return nil; }
    if (![fm fileExistsAtPath:live.path]) {
        NSURL *temporary = [state URLByAppendingPathComponent:[NSUUID.UUID.UUIDString stringByAppendingString:@".tmp"]];
        if (![fm copyItemAtURL:base toURL:temporary error:error]) return nil;
        if (![fm setAttributes:@{NSFilePosixPermissions: @0600} ofItemAtPath:temporary.path error:error] ||
            ![fm moveItemAtURL:temporary toURL:live error:error]) {
            [fm removeItemAtURL:temporary error:nil]; return nil;
        }
    }
    live = Component(folder, relative, NO, error);
    if (!live) return nil;
    NSDictionary *attributes = [fm attributesOfItemAtPath:live.path error:error];
    if (!attributes) return nil;
    if ([attributes[NSFileSize] unsignedLongLongValue] != 1048576) {
        *error = Failure(@"NOR 运行副本必须为 1 MiB"); return nil;
    }
    return live;
}

static NSURL *FirmwareWritableNANDOverlay(NSURL *folder, NSError **error) {
    NSFileManager *fm = NSFileManager.defaultManager;
    NSString *runtime = @".firmware-runtime";
    NSURL *state = [folder URLByAppendingPathComponent:runtime isDirectory:YES];
    if (![fm fileExistsAtPath:state.path] &&
        ![fm createDirectoryAtURL:state withIntermediateDirectories:NO attributes:nil error:error]) return nil;
    state = Component(folder, runtime, YES, error);
    if (!state) return nil;
    NSString *relative = [runtime stringByAppendingPathComponent:@"nand-overlay"];
    NSURL *overlay = [folder URLByAppendingPathComponent:relative isDirectory:YES];
    if (![fm fileExistsAtPath:overlay.path] &&
        ![fm createDirectoryAtURL:overlay withIntermediateDirectories:NO attributes:nil error:error]) return nil;
    return Component(folder, relative, YES, error);
}

static NSDictionary *FirmwareBootProfile(NSURL *folder, NSDictionary *manifest, NSError **error) {
    NSDictionary *target = FirmwareTargetProfile(manifest, error);
    if (!target) return nil;
    if ([target[@"boot"] isEqual:@"kboot"]) {
        if (!ValidMachineOptions(manifest[@"machineOptions"] ?: @{}, target, error)) return nil;
        NSMutableDictionary *options = [NSMutableDictionary dictionaryWithDictionary:manifest[@"machineOptions"] ?: @{}];
        if ([target[@"board"] isEqual:@"n42ap"]) {
            if (!options[@"ppn"]) options[@"ppn"] = @"on";
            if (!options[@"camera"]) options[@"camera"] = @"on";
            if (!options[@"quiet-boot"]) options[@"quiet-boot"] = @"on";
        }
        NSURL *writableNOR = nil;
        if (manifest[@"files"][@"nor"]) {
            writableNOR = FirmwareWritableNOR(folder, manifest, error);
            if (!writableNOR) return nil;
        }
        NSURL *nandOverlay = nil;
        // Raw generated stores are writable in place. They reject overlays;
        // overlays belong only to old directory-backed NAND representations.
        NSURL *geometryURL = [folder URLByAppendingPathComponent:[manifest[@"files"][@"nand"] stringByAppendingPathComponent:@"geometry.json"]];
        NSDictionary *geometry = [NSJSONSerialization JSONObjectWithData:[NSData dataWithContentsOfURL:geometryURL] ?: [NSData data] options:0 error:nil];
        BOOL rawStore = [geometry[@"storage_format"] isKindOfClass:NSString.class];
        if ([target[@"mutableNAND"] boolValue]) {
            if(!ValidateNANDStoreShape(folder, manifest[@"files"][@"nand"], target[@"board"], error)) return nil;
        } else if (([target[@"board"] isEqual:@"n88ap"] || [target[@"board"] isEqual:@"n90ap"]) && !rawStore) {
            nandOverlay = FirmwareWritableNANDOverlay(folder, error);
            if (!nandOverlay) return nil;
        }
        NSMutableArray<NSString *> *globals = [NSMutableArray array];
        if ([target[@"board"] isEqual:@"n42ap"] && options[@"imei"])
            [globals addObject:[@"ios-baseband.imei=" stringByAppendingString:options[@"imei"]]];
        for (NSString *key in @[@"imsi", @"iccid"]) if (options[key]) {
            [globals addObject:[NSString stringWithFormat:@"ios-baseband.%@=%@",key,options[key]]];
            [options removeObjectForKey:key];
        }
        return @{ @"target": target, @"source": @"kboot", @"arguments": @"",
            @"options": options, @"globals": globals, @"writableNOR": writableNOR.path ?: @"",
            @"nandOverlay": nandOverlay.path ?: @"" };
    }
    if([target[@"board"] isEqual:@"n72ap"]) {
        NSURL *writable=FirmwareWritableNOR(folder, manifest, error);
        if(!writable)return nil;
        NSMutableDictionary *options=[NSMutableDictionary dictionary];
        NSDictionary *lockForN72=@{};
        NSURL *lockURL=[folder URLByAppendingPathComponent:@"device.lock.json"];
        if([NSFileManager.defaultManager fileExistsAtPath:lockURL.path]) {
            NSData *lockData=[NSData dataWithContentsOfURL:lockURL options:0 error:error];
            id lockObject=lockData ? [NSJSONSerialization JSONObjectWithData:lockData options:0 error:error] : nil;
            if(![lockObject isKindOfClass:NSDictionary.class])return nil;
            lockForN72=lockObject;
        }
        NSDictionary *machineForN72=[lockForN72[@"machine"] isKindOfClass:NSDictionary.class] ? lockForN72[@"machine"] : @{};
        for(NSString *key in @[@"wifi-mac",@"bt-mac",@"ecid"]) if(machineForN72[key]) options[key]=machineForN72[key];
        NSMutableArray *arguments=[NSMutableArray arrayWithArray:@[@"serial=3",@"debug=0x8"]];
        id declared=manifest[@"bootArguments"];
        if([declared isKindOfClass:NSArray.class]) for(id arg in declared) {
            if(![arg isKindOfClass:NSString.class] || ![(NSString *)arg length] ||
               [arg rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location!=NSNotFound) {
                *error=Failure(@"n72 启动参数清单无效");return nil;
            }
            if(![arguments containsObject:arg])[arguments addObject:arg];
        }
        id extra=target[@"bootArgs"];
        if([extra isKindOfClass:NSString.class] && [(NSString *)extra length]) {
            NSMutableSet *seen=[NSMutableSet setWithArray:arguments];
            for(NSString *value in [(NSString *)extra componentsSeparatedByString:@" "])
                if(value.length && ![seen containsObject:value]) {[arguments addObject:value];[seen addObject:value];}
        }
        NSUInteger droppedArguments = 0;
        NSString *bootArguments = CompactN72BootArguments(arguments, &droppedArguments, error);
        if (!bootArguments) return nil;
        if (droppedArguments) {
            fprintf(stderr, "[FIRMWARE-BOOT] n72 compacted boot args dropped=%lu\n",
                    (unsigned long)droppedArguments);
        }
        return @{@"target":target,@"source":@"prepared-helpers",@"arguments":bootArguments,
                 @"options":options,@"globals":@[],@"writableNOR":writable.path};
    }
    NSDictionary *lock = @{};
    if ([NSFileManager.defaultManager fileExistsAtPath:[folder URLByAppendingPathComponent:@"device.lock.json"].path]) {
        NSURL *url = Component(folder, @"device.lock.json", NO, error);
        if (!url) return nil;
        NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:url.path error:error];
        if (!attributes) return nil;
        if ([attributes[NSFileSize] unsignedLongLongValue] > 2 * 1024 * 1024) {
            *error = Failure(@"设备准备清单过大"); return nil;
        }
        NSData *data = [NSData dataWithContentsOfURL:url options:0 error:error];
        if (!data) return nil;
        id object = [NSJSONSerialization JSONObjectWithData:data options:0 error:error];
        if (![object isKindOfClass:NSDictionary.class]) {
            if (object) *error = Failure(@"设备准备清单必须为对象"); return nil;
        }
        lock = object;
    }
    id machine = lock[@"machine"] ?: @{};
    if (![machine isKindOfClass:NSDictionary.class]) {
        *error = Failure(@"设备准备参数类型无效"); return nil;
    }
    id package = lock[@"guest_package"];
    BOOL helpers = [package isKindOfClass:NSDictionary.class] &&
        (([package[@"hooks"] isKindOfClass:NSArray.class] && [package[@"hooks"] count]) ||
         ([package[@"jobs"] isKindOfClass:NSArray.class] && [package[@"jobs"] count]));
    NSString *source = @"console";
    id arguments = manifest[@"bootArguments"];
    if (arguments) source = @"manifest";
    else if (machine[@"boot-args"]) { arguments = machine[@"boot-args"]; source = @"preparation"; }
    else if (helpers) {
        // Keep guest code-signature enforcement enabled. Ad-hoc prepared
        // helpers require a separately signed guest-side installation path.
        arguments = @"serial=3 debug=0x8";
        source = @"prepared-helpers";
    } else arguments = @"serial=3 debug=0x8";
    if (!ValidBootArguments(arguments)) {
        *error = Failure(@"启动参数必须为可打印 ASCII，展开后不超过 255 字节"); return nil;
    }
    NSMutableDictionary *options = [NSMutableDictionary dictionary];
    for (NSString *key in @[@"wifi-mac", @"bt-mac"]) {
        if (machine[key]) {
            if (!ValidMachineMAC(machine[key])) { *error = Failure(@"准备清单中的设备地址无效"); return nil; }
            options[key] = machine[key];
        }
    }
    NSURL *writable = FirmwareWritableNOR(folder, manifest, error);
    if (!writable) return nil;
    return @{@"target": target, @"arguments": arguments, @"source": source, @"options": options, @"writableNOR": writable.path};
}

static NSString *FirmwareMachine(NSURL *folder, NSDictionary *manifest, NSDictionary *profile) {
    NSDictionary *files = manifest[@"files"];
    NSDictionary *target = profile[@"target"] ?: FirmwareTargetProfile(manifest, nil);
    if ([target[@"board"] isEqual:@"n72ap"]) {
        NSMutableString *machine=[[NSString stringWithFormat:@"%@,bootrom=%@,nor=%@,nand=%@,nor-rw=%@,boot-args=%@",
            target[@"machine"],MachineEscape([folder URLByAppendingPathComponent:files[@"bootrom"]].path),
            MachineEscape([folder URLByAppendingPathComponent:files[@"nor"]].path),
            MachineEscape([folder URLByAppendingPathComponent:files[@"nand"]].path),
            MachineEscape(profile[@"writableNOR"]),MachineEscape(profile[@"arguments"])] mutableCopy];
        for(NSString *key in @[@"iboot",@"gidBlobs"]) if(files[key])
            [machine appendFormat:@",%@=%@",[key isEqual:@"iboot"] ? @"direct-iboot" : @"gid-blobs",
                MachineEscape([folder URLByAppendingPathComponent:files[key]].path)];
        NSDictionary *options=[profile[@"options"] isKindOfClass:NSDictionary.class] ? profile[@"options"] : @{};
        for(NSString *key in [[options allKeys] sortedArrayUsingSelector:@selector(compare:)])
            [machine appendFormat:@",%@=%@",key,MachineEscape(options[key])];
        if(manifest[@"aesUID"]) [machine appendFormat:@",aes-uid=%@",manifest[@"aesUID"]];
        if(manifest[@"ecid"]) [machine appendFormat:@",ecid=%@",manifest[@"ecid"]];
        return machine;
    }
    if ([target[@"boot"] isEqual:@"kboot"]) {
        NSMutableString *machine = [[NSString stringWithFormat:@"%@,kboot=%@,nand=%@",
            target[@"machine"], MachineEscape([folder URLByAppendingPathComponent:files[@"kboot"]].path),
            MachineEscape([folder URLByAppendingPathComponent:files[@"nand"]].path)] mutableCopy];
        if (files[@"nor"]) {
            [machine appendFormat:@",nor=%@,nor-rw=%@", MachineEscape([folder URLByAppendingPathComponent:files[@"nor"]].path),
                MachineEscape(profile[@"writableNOR"])];
        }
        if ([profile[@"nandOverlay"] length])
            [machine appendFormat:@",nand-overlay=%@", MachineEscape(profile[@"nandOverlay"])];
        [machine appendString:@",baseband=on"];
        for (NSString *key in [[profile[@"options"] allKeys] sortedArrayUsingSelector:@selector(compare:)]) {
        if ([target[@"board"] isEqual:@"n42ap"] && [key isEqual:@"imei"]) continue;
            [machine appendFormat:@",%@=%@", key, MachineEscape(profile[@"options"][key])];
        }
        return machine;
    }
    NSString *nor = [folder URLByAppendingPathComponent:files[@"nor"]].path;
    NSMutableString *machine = [[NSString stringWithFormat:@"%@,bootrom=%@,nor=%@,nand=%@,nor-rw=%@,boot-args=%@",
        target[@"machine"],
        MachineEscape([folder URLByAppendingPathComponent:files[@"bootrom"]].path), MachineEscape(nor),
        MachineEscape([folder URLByAppendingPathComponent:files[@"nand"]].path), MachineEscape(profile[@"writableNOR"]),
        MachineEscape(profile[@"arguments"])] mutableCopy];
    // Persist emulated NOR writes in its separate live copy. Preserve the base
    // NOR and the existing NAND; never reset state on a later launch.
    for (NSString *key in @[@"iboot", @"gidBlobs"]) {
        if (files[key]) [machine appendFormat:@",%@=%@", [key isEqual:@"iboot"] ? @"direct-iboot" : @"gid-blobs",
                        MachineEscape([folder URLByAppendingPathComponent:files[key]].path)];
    }
    if (manifest[@"aesUID"]) [machine appendFormat:@",aes-uid=%@", manifest[@"aesUID"]];
    if (manifest[@"ecid"]) [machine appendFormat:@",ecid=%@", manifest[@"ecid"]];
    for (NSString *key in [[profile[@"options"] allKeys] sortedArrayUsingSelector:@selector(compare:)])
        [machine appendFormat:@",%@=%@", key, MachineEscape(profile[@"options"][key])];
    return machine;
}
