/* Offline Foundation/argv contract on Xcode host. No guest or iOS app runs. */
#import <Foundation/Foundation.h>
#import <assert.h>
#import <stdio.h>
static NSError *Failure(NSString *reason) {
    return [NSError errorWithDomain:@"BootProfileContract" code:1 userInfo:@{NSLocalizedDescriptionKey:reason}];
}
// The real shared path resolver is extracted from main.m by the build.
// macOS Foundation imports Carbon's Component typedef; alias only the local
// function spelling in this host fixture, keeping its complete body intact.
#define Component FirmwareFixtureComponent
#include FIRMWARE_COMPONENT_CONTRACT
#import "../firmware/ios/BootProfile.inc"

static void writeLock(NSURL *folder, id value) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:value options:0 error:nil];
    assert([data writeToURL:[folder URLByAppendingPathComponent:@"device.lock.json"] atomically:YES]);
}
int main(void) {
    @autoreleasepool {
        NSFileManager *fm = NSFileManager.defaultManager;
        NSURL *folder = [[NSURL fileURLWithPath:NSTemporaryDirectory() isDirectory:YES]
            URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
        assert([fm createDirectoryAtURL:folder withIntermediateDirectories:YES attributes:nil error:nil]);
        NSURL *baseNOR = [folder URLByAppendingPathComponent:@"nor.bin"];
        assert([[NSMutableData dataWithLength:1048576] writeToURL:baseNOR atomically:YES]);
        NSMutableDictionary *manifest = [@{@"format": @1, @"board": @"n72ap", @"machine": @"iPod-Touch",
            @"files": @{@"bootrom": @"bootrom.bin", @"nor": @"nor.bin",
            @"nand": @"nand", @"iboot": @"iBoot.bin", @"gidBlobs": @"gid-blobs.bin"},
            @"aesUID": @"hardware", @"ecid": @"0x1234"} mutableCopy];
        assert([FirmwareBoardProfileForBoardConfig(@"n72ap")[@"machine"] isEqual:@"iPod-Touch"]);
        assert([FirmwareBoardProfileForBoardConfig(@"n88ap")[@"machine"] isEqual:@"n88"]);
        assert([FirmwareBoardProfileForBoardConfig(@"n42ap")[@"machine"] isEqual:@"iPhone-5"]);
        assert(!FirmwareBoardProfileForBoardConfig(@"n90ap"));
        NSError *error = nil;
        NSDictionary *profile = FirmwareBootProfile(folder, manifest, &error);
        assert(profile && !error && [profile[@"arguments"] isEqual:@"serial=3 debug=0x8"]);
        assert(![profile[@"writableNOR"] isEqual:baseNOR.path]);
        NSMutableData *liveNOR = [NSMutableData dataWithContentsOfFile:profile[@"writableNOR"]];
        ((unsigned char *)liveNOR.mutableBytes)[0] = 42;
        assert([liveNOR writeToFile:profile[@"writableNOR"] atomically:YES]);
        NSDictionary *lock = @{@"guest_package": @{@"hooks": @[@"/usr/lib/helper.dylib"], @"jobs": @[]},
            @"machine": @{@"wifi-mac": @"02:11:22:33:44:55", @"bt-mac": @"02:aa:bb:cc:dd:ee"}};
        writeLock(folder, lock);
        profile = FirmwareBootProfile(folder, manifest, &error);
        assert(profile && !error && [profile[@"source"] isEqual:@"prepared-helpers"]);
        assert(((const unsigned char *)[NSData dataWithContentsOfFile:profile[@"writableNOR"]].bytes)[0] == 42);
        assert(((const unsigned char *)[NSData dataWithContentsOfURL:baseNOR].bytes)[0] == 0);
        assert([profile[@"arguments"] containsString:@"amfi_allow_any_signature=1"]);
        assert([profile[@"arguments"] containsString:@"cs_enforcement_disable=1"]);
        assert(!manifest[@"bootArguments"]);
        NSString *machine = FirmwareMachine(folder, manifest, profile);
        assert([machine containsString:@",boot-args=amfi_allow_any_signature=1"]);
        assert([machine containsString:@",nor-rw="] && [machine containsString:@",direct-iboot="]);
        assert([machine containsString:@",gid-blobs="] && [machine containsString:@",aes-uid=hardware"]);
        assert([machine containsString:@",wifi-mac=02:11:22:33:44:55"]);
        assert([machine containsString:@",bt-mac=02:aa:bb:cc:dd:ee"]);
        manifest[@"bootArguments"] = @"serial=3 note=50%,value";
        profile = FirmwareBootProfile(folder, manifest, &error);
        assert(profile && [profile[@"source"] isEqual:@"manifest"]);
        assert([FirmwareMachine(folder, manifest, profile) containsString:@"note=50%,,value"]);
        [manifest removeObjectForKey:@"bootArguments"];
        writeLock(folder, @{@"machine": @{@"boot-args": @"serial=3 custom=1"}});
        profile = FirmwareBootProfile(folder, manifest, &error);
        assert(profile && [profile[@"source"] isEqual:@"preparation"] && [profile[@"arguments"] isEqual:@"serial=3 custom=1"]);
        assert(ValidBootArguments(@""));
        assert(ValidBootArguments([@"" stringByPaddingToLength:255 withString:@"a" startingAtIndex:0]));
        assert(!ValidBootArguments([@"" stringByPaddingToLength:256 withString:@"a" startingAtIndex:0]));
        assert(ValidBootArguments([@"" stringByPaddingToLength:127 withString:@"%" startingAtIndex:0]));
        assert(!ValidBootArguments([@"" stringByPaddingToLength:128 withString:@"%" startingAtIndex:0]));
        assert(!ValidBootArguments(@"serial=3\n-M other") && !ValidBootArguments(@[]) && !ValidBootArguments(@"中文"));
        writeLock(folder, @{@"machine": @{@"wifi-mac": @"02:11:22:33:44:55,other"}});
        error = nil; assert(!FirmwareBootProfile(folder, manifest, &error) && error);
        writeLock(folder, @{@"machine": @[]});
        error = nil; assert(!FirmwareBootProfile(folder, manifest, &error) && error);
        writeLock(folder, @{@"guest_package": @{@"jobs": @[@"com.example.helper"]}});
        error = nil; profile = FirmwareBootProfile(folder, manifest, &error);
        assert(profile && !error && [profile[@"source"] isEqual:@"prepared-helpers"]);

        NSURL *n88 = [folder URLByAppendingPathComponent:@"n88" isDirectory:YES];
        assert([fm createDirectoryAtURL:n88 withIntermediateDirectories:YES attributes:nil error:nil]);
        assert([[NSData data] writeToURL:[n88 URLByAppendingPathComponent:@"kboot.bin"] atomically:YES]);
        assert([[NSMutableData dataWithLength:1048576] writeToURL:[n88 URLByAppendingPathComponent:@"nor.bin"] atomically:YES]);
        NSURL *n88Nand = [n88 URLByAppendingPathComponent:@"nand" isDirectory:YES];
        assert([fm createDirectoryAtURL:n88Nand withIntermediateDirectories:YES attributes:nil error:nil]);
        assert([[NSData data] writeToURL:[n88Nand URLByAppendingPathComponent:@"geometry.json"] atomically:YES]);
        for (NSUInteger bus = 0; bus < 2; bus++) for (NSUInteger ce = 0; ce < 4; ce++)
            assert([[NSData data] writeToURL:[n88Nand URLByAppendingPathComponent:[NSString stringWithFormat:@"bus%lu-ce%lu.pages", (unsigned long)bus, (unsigned long)ce]] atomically:YES]);
        NSDictionary *n88Manifest = @{@"format": @1, @"board": @"n88ap", @"machine": @"n88",
            @"files": @{@"kboot": @"kboot.bin", @"nor": @"nor.bin", @"nand": @"nand"},
            @"machineOptions": @{@"imei": @"123456789012345", @"rtc-epoch": @"1262304000"}};
        error = nil;
        NSDictionary *n88Profile = FirmwareTargetProfile(n88Manifest, &error);
        assert(n88Profile && [n88Profile[@"recipe"] isEqual:@"k48"]);
        NSDictionary *n88Boot = FirmwareBootProfile(n88, n88Manifest, &error);
        assert(n88Boot && !error && [n88Boot[@"source"] isEqual:@"kboot"]);
        NSString *n88Machine = FirmwareMachine(n88, n88Manifest, n88Boot);
        assert([n88Machine hasPrefix:@"n88,kboot="] && [n88Machine containsString:@",nand="] &&
            [n88Machine containsString:@",nor-rw="] && [n88Machine containsString:@",nand-overlay="] &&
            [n88Machine containsString:@",baseband=on"] && [n88Machine containsString:@",imei=123456789012345"] &&
            [n88Machine containsString:@",rtc-epoch=1262304000"]);

        NSURL *n42 = [folder URLByAppendingPathComponent:@"n42" isDirectory:YES];
        assert([fm createDirectoryAtURL:n42 withIntermediateDirectories:YES attributes:nil error:nil]);
        assert([[NSData data] writeToURL:[n42 URLByAppendingPathComponent:@"kboot.bin"] atomically:YES]);
        NSURL *n42Nand = [n42 URLByAppendingPathComponent:@"nand" isDirectory:YES];
        assert([fm createDirectoryAtURL:n42Nand withIntermediateDirectories:YES attributes:nil error:nil]);
        assert([[NSData data] writeToURL:[n42Nand URLByAppendingPathComponent:@"geometry.json"] atomically:YES]);
        for (NSUInteger bus = 0; bus < 2; bus++)
            assert([[NSData data] writeToURL:[n42Nand URLByAppendingPathComponent:[NSString stringWithFormat:@"bus%lu-ce0.pages", (unsigned long)bus]] atomically:YES]);
        NSDictionary *n42Manifest = @{@"format": @1, @"board": @"n42ap", @"machine": @"iPhone-5",
            @"files": @{@"kboot": @"kboot.bin", @"nand": @"nand"},
            @"machineOptions": @{@"ppn": @"on", @"camera": @"on", @"quiet-boot": @"on",
                @"imei": @"987654321012345"}};
        error = nil;
        NSDictionary *n42Profile = FirmwareTargetProfile(n42Manifest, &error);
        assert(n42Profile && [n42Profile[@"recipe"] isEqual:@"n42"]);
        NSDictionary *n42Boot = FirmwareBootProfile(n42, n42Manifest, &error);
        assert(n42Boot && !error && [n42Boot[@"source"] isEqual:@"kboot"]);
        assert([n42Boot[@"globals"] isEqual:@[@"ios-baseband.imei=987654321012345"]]);
        NSString *n42Machine = FirmwareMachine(n42, n42Manifest, n42Boot);
        assert([n42Machine hasPrefix:@"iPhone-5,kboot="] && [n42Machine containsString:@",nand="] &&
            [n42Machine containsString:@",baseband=on"] && [n42Machine containsString:@",ppn=on"] &&
            [n42Machine containsString:@",camera=on"] &&
            [n42Machine containsString:@",quiet-boot=on"] && ![n42Machine containsString:@",imei="]);
        error = nil;
        assert(!FirmwareTargetProfile(@{@"board": @"n42ap", @"machine": @"n88"}, &error) && error);
        error = nil;
        assert(!ValidMachineOptions(@{@"ppn": @"off"}, n42Profile, &error) && error);
        [fm removeItemAtURL:folder error:nil];
        puts("Offline prepared boot profile contracts passed: n72 compatibility, n88 KBoot, n42 KBoot and typed machine options. No guest executed.");
    }
    return 0;
}
