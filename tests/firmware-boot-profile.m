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
        NSMutableDictionary *manifest = [@{@"files": @{@"bootrom": @"bootrom.bin", @"nor": @"nor.bin",
            @"nand": @"nand", @"iboot": @"iBoot.bin", @"gidBlobs": @"gid-blobs.bin"},
            @"aesUID": @"hardware", @"ecid": @"0x1234"} mutableCopy];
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
        [fm removeItemAtURL:folder error:nil];
        puts("Offline prepared boot profile contracts passed: existing-instance metadata, explicit arguments, identity and bounds. No guest executed.");
    }
    return 0;
}
