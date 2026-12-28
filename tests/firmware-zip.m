/* Offline Foundation/file contract on the Xcode host, not iOS behavior evidence. */
#import <Foundation/Foundation.h>
#import <sys/stat.h>
#import <unistd.h>
#import <stdint.h>
#import <stdio.h>
#import <assert.h>
static NSError *Failure(NSString *reason) {
    return [NSError errorWithDomain:@"SyntheticZIP" code:1 userInfo:@{NSLocalizedDescriptionKey:reason}];
}
#import "../firmware/ios/IPSWPrepareInspect.inc"
#import "../firmware/ios/IPSWArchive.inc"

int main(int argc, char **argv) {
    @autoreleasepool {
        assert([FirmwareBoardProfileForBoardConfig(@"n72ap")[@"machine"] isEqual:@"iPod-Touch"]);
        assert([FirmwareBoardProfileForBoardConfig(@" N72AP ")[@"machine"] isEqual:@"iPod-Touch"]);
        assert([FirmwareBoardProfileForBoardConfig(@"n88ap")[@"machine"] isEqual:@"n88"]);
        assert([FirmwareBoardProfileForBoardConfig(@"n42ap")[@"machine"] isEqual:@"iPhone-5"]);
        assert([FirmwareBoardProfileForBoardConfig(@"n90ap")[@"machine"] isEqual:@"iPhone-4"]);
        assert(argc == 3);
        NSURL *fixtures = [NSURL fileURLWithPath:@(argv[1]) isDirectory:YES];
        NSURL *output = [NSURL fileURLWithPath:@(argv[2]) isDirectory:YES];
        [NSFileManager.defaultManager createDirectoryAtURL:output withIntermediateDirectories:YES attributes:nil error:nil];
        unsigned checked = 0;
        for (NSURL *zip in [NSFileManager.defaultManager contentsOfDirectoryAtURL:fixtures includingPropertiesForKeys:nil options:0 error:nil]) {
            NSURL *recordFolder = [output URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
            NSURL *destination = [recordFolder URLByAppendingPathComponent:@"extracted" isDirectory:YES];
            assert([NSFileManager.defaultManager createDirectoryAtURL:recordFolder withIntermediateDirectories:NO attributes:nil error:nil]);
            NSError *error = nil;
            fprintf(stderr, "[ZIP-CONTRACT] %s\n", zip.lastPathComponent.UTF8String); fflush(stderr);
            BOOL expected = [zip.lastPathComponent hasPrefix:@"valid-"];
            __block uint64_t previous = 0, expectedTotal = 0; __block unsigned updates = 0;
            BOOL result = ExtractIPSW(zip, destination, ^BOOL { return NO; }, ^(uint64_t done, uint64_t total) {
                assert(done <= total && done >= previous);
                if (!updates) { assert(done == 0); expectedTotal = total; }
                else assert(total == expectedTotal);
                previous = done; updates++;
            }, &error);
            if (result != expected) { fprintf(stderr, "ZIP contract failed: %s: %s\n", zip.lastPathComponent.UTF8String, error.description.UTF8String); return 1; }
            assert(result || ![NSFileManager.defaultManager fileExistsAtPath:destination.path]);
            if (!result) assert(error.localizedDescription.length > 0);
            if (result) {
                assert(updates >= 2 && previous == expectedTotal);
                assert([NSFileManager.defaultManager fileExistsAtPath:[destination URLByAppendingPathComponent:@"Firmware/test.bin"].path]);
                NSError *inspectError = nil;
                NSDictionary *summary = IPSWPreparationSummary(@{@"folder":recordFolder}, &inspectError);
                assert(summary && !inspectError && [summary[@"version"] isEqual:@"4.2.1"] &&
                    [summary[@"build"] isEqual:@"8C148"] && [summary[@"product"] isEqual:@"iPod2,1"] &&
                    [summary[@"boards"] isEqual:@"n72ap"] && [summary[@"target"] isEqual:@"iPod touch 2G · iPod-Touch (n72)"] &&
                    [summary[@"identityCount"] unsignedIntegerValue] == 1 &&
                    [summary[@"nandEpoch"] isKindOfClass:NSString.class] && [summary[@"nandEpoch"] isEqual:@"2"]);
                [NSFileManager.defaultManager removeItemAtURL:recordFolder error:nil];
            } else {
                [NSFileManager.defaultManager removeItemAtURL:recordFolder error:nil];
            }
            checked++;
        }
        __block BOOL canceled = NO;
        NSError *error = nil;
        NSURL *recordFolder = [output URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
        NSURL *destination = [recordFolder URLByAppendingPathComponent:@"extracted" isDirectory:YES];
        assert([NSFileManager.defaultManager createDirectoryAtURL:recordFolder withIntermediateDirectories:NO attributes:nil error:nil]);
        assert(!ExtractIPSW([fixtures URLByAppendingPathComponent:@"valid-deflate.zip"], destination,
            ^BOOL { return canceled; }, ^(uint64_t done, uint64_t total) { if (done > 32768) canceled = YES; }, &error));
        assert(![NSFileManager.defaultManager fileExistsAtPath:destination.path]);
        [NSFileManager.defaultManager removeItemAtURL:recordFolder error:nil];
        // Expiration after the last output chunk must not publish a completed extraction.
        canceled = NO; error = nil;
        assert([NSFileManager.defaultManager createDirectoryAtURL:recordFolder withIntermediateDirectories:NO attributes:nil error:nil]);
        assert(!ExtractIPSW([fixtures URLByAppendingPathComponent:@"valid-deflate.zip"], destination,
            ^BOOL { return canceled; }, ^(uint64_t done, uint64_t total) { if (done && done == total) canceled = YES; }, &error));
        assert(![NSFileManager.defaultManager fileExistsAtPath:destination.path]);
        [NSFileManager.defaultManager removeItemAtURL:recordFolder error:nil];
        NSURL *copy = [output URLByAppendingPathComponent:@"copy.ipsw"];
        NSURL *source = [fixtures URLByAppendingPathComponent:@"valid-deflate.zip"];
        error = nil;
        assert(CopyIPSWFile(source,copy,^BOOL { return NO; },^(uint64_t done,uint64_t total) { assert(done <= total); },&error));
        NSData *original = [NSData dataWithContentsOfURL:source];
        assert([original isEqual:[NSData dataWithContentsOfURL:copy]]);
        // A failed retry cannot overwrite or delete a previously completed copy.
        error = nil;
        assert(!CopyIPSWFile(source,copy,^BOOL { return NO; },^(uint64_t done,uint64_t total) {},&error));
        assert([original isEqual:[NSData dataWithContentsOfURL:copy]]);
        [NSFileManager.defaultManager removeItemAtURL:copy error:nil];
        error = nil; canceled = NO;
        assert(!CopyIPSWFile(source,copy,^BOOL { return canceled; },^(uint64_t done,uint64_t total) { canceled = YES; },&error));
        assert(![NSFileManager.defaultManager fileExistsAtPath:copy.path]);
        // DeviceClass-only legacy manifests (no BoardConfig) must still resolve board target and avoid n42ap key errors.
        NSURL *legacyFolder = [output URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
        NSURL *legacyExtracted = [legacyFolder URLByAppendingPathComponent:@"extracted" isDirectory:YES];
        assert([NSFileManager.defaultManager createDirectoryAtURL:legacyExtracted withIntermediateDirectories:YES attributes:nil error:nil]);
        NSDictionary *legacyManifest = @{
            @"ProductVersion": @"4.2.1",
            @"ProductBuildVersion": @"8C148",
            @"SupportedProductTypes": @[@"iPod2,1"],
            @"BuildIdentities": @[@{
                @"Info": @{@"DeviceClass": @"N72AP", @"RestoreBehavior": @"Erase"},
                @"Manifest": @{}
            }]
        };
        NSData *legacyData = [NSPropertyListSerialization dataWithPropertyList:legacyManifest format:NSPropertyListXMLFormat_v1_0 options:0 error:nil];
        assert(legacyData && [legacyData writeToURL:[legacyExtracted URLByAppendingPathComponent:@"BuildManifest.plist"] atomically:YES]);
        NSError *legacyError = nil;
        NSDictionary *legacySummary = IPSWPreparationSummary(@{@"folder": legacyFolder}, &legacyError);
        assert(legacySummary && !legacyError);
        assert([legacySummary[@"target"] isEqual:@"iPod touch 2G · iPod-Touch (n72)"]);
        assert([legacySummary[@"publicKeys"] containsString:@"仅 n42ap"]);
        NSURL *componentOnly = [output URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
        NSURL *componentDirectory = [componentOnly URLByAppendingPathComponent:@"components" isDirectory:YES];
        assert([NSFileManager.defaultManager createDirectoryAtURL:componentDirectory
            withIntermediateDirectories:YES attributes:nil error:nil]);
        assert([legacyData writeToURL:[componentDirectory URLByAppendingPathComponent:@"BuildManifest.plist"]
            atomically:YES]);
        NSError *componentError = nil;
        NSDictionary *componentSummary = IPSWPreparationSummary(@{@"folder": componentOnly}, &componentError);
        assert(componentSummary && !componentError);
        assert([componentSummary[@"target"] isEqual:@"iPod touch 2G · iPod-Touch (n72)"]);
        assert(![NSFileManager.defaultManager fileExistsAtPath:
            [componentOnly URLByAppendingPathComponent:@"extracted/BuildManifest.plist"].path]);
        [NSFileManager.defaultManager removeItemAtURL:componentOnly error:nil];
        [NSFileManager.defaultManager removeItemAtURL:legacyFolder error:nil];
        printf("Offline IPSW ZIP contracts passed: %u archives plus cancellation. Progress boundaries, expiration and atomic import checks pass. No guest executed.\n", checked);
    }
}
