/* Offline Foundation/argv contract on Xcode host. No guest or iOS app runs. */
#import <Foundation/Foundation.h>
#import <assert.h>
#import <fcntl.h>
#import <stdint.h>
#import <stdio.h>
#import <unistd.h>
static NSError *Failure(NSString *reason) {
    return [NSError errorWithDomain:@"BootProfileContract" code:1 userInfo:@{NSLocalizedDescriptionKey:reason}];
}
// The real shared path resolver is extracted from main.m by the build.
// macOS Foundation imports Carbon's Component typedef; alias only the local
// function spelling in this host fixture, keeping its complete body intact.
#define Component FirmwareFixtureComponent
#include FIRMWARE_COMPONENT_CONTRACT
#import "../firmware/ios/BootProfile.inc"
#import "../firmware/ios/FirmwareNANDValidation.inc"

static void writeLock(NSURL *folder, id value) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:value options:0 error:nil];
    assert([data writeToURL:[folder URLByAppendingPathComponent:@"device.lock.json"] atomically:YES]);
}

static void writeJSON(NSURL *url, NSDictionary *value) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:value options:0 error:nil];
    assert(data && [data writeToURL:url atomically:YES]);
}

static void createSparseFile(NSURL *url, uint64_t size) {
    int fd = open(url.fileSystemRepresentation, O_CREAT | O_RDWR | O_TRUNC, 0600);
    assert(fd >= 0);
    assert(ftruncate(fd, (off_t)size) == 0);
    assert(close(fd) == 0);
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
        assert([FirmwareBoardProfileForBoardConfig(@"n90ap")[@"machine"] isEqual:@"iPhone-4"]);
        NSError *error = nil;
        NSDictionary *profile = FirmwareBootProfile(folder, manifest, &error);
        assert(profile && !error && [profile[@"arguments"] isEqual:@"serial=3 debug=0x8"]);
        assert([profile[@"writableNOR"] isKindOfClass:NSString.class] &&
            ![profile[@"writableNOR"] isEqual:baseNOR.path] &&
            [profile[@"writableNOR"] hasSuffix:@"/.firmware-runtime/nor.bin"]);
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
        assert([profile[@"arguments"] isEqual:@"serial=3 debug=0x8"]);
        assert(!manifest[@"bootArguments"]);
        NSString *machine = FirmwareMachine(folder, manifest, profile);
        assert([machine containsString:@",boot-args=serial=3 debug=0x8"]);
        assert([machine containsString:@",nor-rw="] && [machine containsString:@",direct-iboot="]);
        assert(([machine containsString:[NSString stringWithFormat:@",nor=%@,nand=",baseNOR.path]]));
        assert([machine containsString:[@",nor-rw=" stringByAppendingString:profile[@"writableNOR"]]]);
        assert(![profile[@"writableNOR"] isEqual:baseNOR.path]);
        assert([machine containsString:@",gid-blobs="] && [machine containsString:@",aes-uid=hardware"]);
        assert([machine containsString:@",wifi-mac=02:11:22:33:44:55"]);
        assert([machine containsString:@",bt-mac=02:aa:bb:cc:dd:ee"]);
        manifest[@"bootArguments"] = @[@"serial=3", @"note=50%,value"];
        profile = FirmwareBootProfile(folder, manifest, &error);
        assert(profile && [profile[@"source"] isEqual:@"prepared-helpers"] &&
            [profile[@"arguments"] containsString:@"note=50%,value"]);
        assert([FirmwareMachine(folder, manifest, profile) containsString:@"note=50%,,value"]);
        [manifest removeObjectForKey:@"bootArguments"];
        NSMutableString *oversized = [NSMutableString stringWithString:@"optional="];
        [oversized appendString:[@"" stringByPaddingToLength:300 withString:@"x" startingAtIndex:0]];
        manifest[@"bootArguments"] = @[oversized];
        error = nil;
        profile = FirmwareBootProfile(folder, manifest, &error);
        assert(profile && !error && [profile[@"arguments"] isEqual:@"serial=3 debug=0x8"]);
        [manifest removeObjectForKey:@"bootArguments"];
        writeLock(folder, @{@"machine": @{@"boot-args": @"serial=3 custom=1"}});
        profile = FirmwareBootProfile(folder, manifest, &error);
        assert(profile && [profile[@"source"] isEqual:@"prepared-helpers"] &&
            [profile[@"arguments"] isEqual:@"serial=3 debug=0x8"]);
        assert(ValidBootArguments(@""));
        assert(ValidBootArguments([@"" stringByPaddingToLength:255 withString:@"a" startingAtIndex:0]));
        assert(!ValidBootArguments([@"" stringByPaddingToLength:256 withString:@"a" startingAtIndex:0]));
        assert(ValidBootArguments([@"" stringByPaddingToLength:127 withString:@"%" startingAtIndex:0]));
        assert(!ValidBootArguments([@"" stringByPaddingToLength:128 withString:@"%" startingAtIndex:0]));
        assert(!ValidBootArguments(@"serial=3\n-M other") && !ValidBootArguments(@[]) && !ValidBootArguments(@"中文"));
        manifest[@"bootArguments"] = @[@"serial=3\n-M other"];
        error = nil; assert(!FirmwareBootProfile(folder, manifest, &error) && error);
        [manifest removeObjectForKey:@"bootArguments"];
        manifest[@"bootArguments"] = @[@""];
        error = nil; assert(!FirmwareBootProfile(folder, manifest, &error) && error);
        [manifest removeObjectForKey:@"bootArguments"];
        writeLock(folder, @{@"guest_package": @{@"jobs": @[@"com.example.helper"]}});
        error = nil; profile = FirmwareBootProfile(folder, manifest, &error);
        assert(profile && !error && [profile[@"source"] isEqual:@"prepared-helpers"]);

        NSURL *n88 = [folder URLByAppendingPathComponent:@"n88" isDirectory:YES];
        assert([fm createDirectoryAtURL:n88 withIntermediateDirectories:YES attributes:nil error:nil]);
        assert([[NSData data] writeToURL:[n88 URLByAppendingPathComponent:@"kboot.bin"] atomically:YES]);
        assert([[NSMutableData dataWithLength:1048576] writeToURL:[n88 URLByAppendingPathComponent:@"nor.bin"] atomically:YES]);
        NSURL *n88Nand = [n88 URLByAppendingPathComponent:@"nand" isDirectory:YES];
        assert([fm createDirectoryAtURL:n88Nand withIntermediateDirectories:YES attributes:nil error:nil]);
        writeJSON([n88Nand URLByAppendingPathComponent:@"geometry.json"], @{
            @"buses":@2, @"ce_per_bus":@4, @"blocks_per_ce":@4096, @"pages_per_block":@128,
            @"page_bytes":@4096, @"spare_bytes":@128, @"chip_id":@"0xb614d5ad",
            @"storage_format":@"nand-xor-ff-v2", @"layout":@"generated" });
        uint64_t k48Bytes = UINT64_C(4096) * 128 * (4096 + 128);
        for (NSUInteger bus = 0; bus < 2; bus++) for (NSUInteger ce = 0; ce < 4; ce++)
            createSparseFile([n88Nand URLByAppendingPathComponent:[NSString stringWithFormat:@"bus%lu-ce%lu.pages", (unsigned long)bus, (unsigned long)ce]], k48Bytes);
        error = nil;
        assert(ValidateNANDStoreShape(n88, @"nand", @"n88ap", &error) && !error);
        writeJSON([n88Nand URLByAppendingPathComponent:@"geometry.json"], @{
            @"buses":@2, @"ce_per_bus":@4, @"blocks_per_ce":@4096, @"pages_per_block":@128,
            @"page_bytes":@4096, @"spare_bytes":@128, @"chip_id":@42,
            @"storage_format":@"nand-xor-ff-v2", @"layout":@"generated" });
        error = nil;
        assert(!ValidateNANDStoreShape(n88, @"nand", @"n88ap", &error) && error);
        writeJSON([n88Nand URLByAppendingPathComponent:@"geometry.json"], @{
            @"buses":@2, @"ce_per_bus":@4, @"blocks_per_ce":@4096, @"pages_per_block":@128,
            @"page_bytes":@4096, @"spare_bytes":@128, @"chip_id":@"0xb614d5ad",
            @"storage_format":@"nand-xor-ff-v2", @"layout":@"generated" });
        createSparseFile([n88Nand URLByAppendingPathComponent:@"bus0-ce0.pages"], k48Bytes - 1);
        error = nil;
        assert(!ValidateNANDStoreShape(n88, @"nand", @"n88ap", &error) && error);
        createSparseFile([n88Nand URLByAppendingPathComponent:@"bus0-ce0.pages"], k48Bytes);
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
            [n88Machine containsString:@",nor-rw="] && ![n88Machine containsString:@",nand-overlay="] &&
            [n88Machine containsString:@",baseband=on"] && [n88Machine containsString:@",imei=123456789012345"] &&
            [n88Machine containsString:@",rtc-epoch=1262304000"]);

        NSURL *n42 = [folder URLByAppendingPathComponent:@"n42" isDirectory:YES];
        assert([fm createDirectoryAtURL:n42 withIntermediateDirectories:YES attributes:nil error:nil]);
        assert([[NSData data] writeToURL:[n42 URLByAppendingPathComponent:@"kboot.bin"] atomically:YES]);
        NSURL *n42Nand = [n42 URLByAppendingPathComponent:@"nand" isDirectory:YES];
        assert([fm createDirectoryAtURL:n42Nand withIntermediateDirectories:YES attributes:nil error:nil]);
        writeJSON([n42Nand URLByAppendingPathComponent:@"geometry.json"], @{
            @"buses":@2, @"ce_per_bus":@1, @"blocks_per_ce":@2128, @"pages_per_block":@256,
            @"page_bytes":@16384, @"spare_bytes":@64, @"chip_id":@"0x014e5050",
            @"storage_format":@"nand-xor-ff-v2", @"layout":@"ppn-factory" });
        uint64_t n42Bytes = UINT64_C(2128) * 256 * (16384 + 64);
        for (NSUInteger bus = 0; bus < 2; bus++)
            createSparseFile([n42Nand URLByAppendingPathComponent:[NSString stringWithFormat:@"bus%lu-ce0.pages", (unsigned long)bus]], n42Bytes);
        error = nil;
        assert(ValidateNANDStoreShape(n42, @"nand", @"n42ap", &error) && !error);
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
