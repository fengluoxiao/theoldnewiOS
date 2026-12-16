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
#import "../firmware/ios/IPSWArchive.inc"

int main(int argc, char **argv) {
    @autoreleasepool {
        assert(argc == 3);
        NSURL *fixtures = [NSURL fileURLWithPath:@(argv[1]) isDirectory:YES];
        NSURL *output = [NSURL fileURLWithPath:@(argv[2]) isDirectory:YES];
        [NSFileManager.defaultManager createDirectoryAtURL:output withIntermediateDirectories:YES attributes:nil error:nil];
        unsigned checked = 0;
        for (NSURL *zip in [NSFileManager.defaultManager contentsOfDirectoryAtURL:fixtures includingPropertiesForKeys:nil options:0 error:nil]) {
            NSURL *destination = [output URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
            NSError *error = nil;
            fprintf(stderr, "[ZIP-CONTRACT] %s\n", zip.lastPathComponent.UTF8String); fflush(stderr);
            BOOL expected = [zip.lastPathComponent hasPrefix:@"valid-"];
            BOOL result = ExtractIPSW(zip, destination, ^BOOL { return NO; }, ^(uint64_t done, uint64_t total) { assert(done <= total); }, &error);
            if (result != expected) { fprintf(stderr, "ZIP contract failed: %s: %s\n", zip.lastPathComponent.UTF8String, error.description.UTF8String); return 1; }
            assert(result || ![NSFileManager.defaultManager fileExistsAtPath:destination.path]);
            if (!result) assert(error.localizedDescription.length > 0);
            if (result) {
                assert([NSFileManager.defaultManager fileExistsAtPath:[destination URLByAppendingPathComponent:@"Firmware/test.bin"].path]);
                [NSFileManager.defaultManager removeItemAtURL:destination error:nil];
            }
            checked++;
        }
        __block BOOL canceled = NO;
        NSError *error = nil;
        NSURL *destination = [output URLByAppendingPathComponent:NSUUID.UUID.UUIDString isDirectory:YES];
        assert(!ExtractIPSW([fixtures URLByAppendingPathComponent:@"valid-deflate.zip"], destination,
            ^BOOL { return canceled; }, ^(uint64_t done, uint64_t total) { if (done > 32768) canceled = YES; }, &error));
        assert(![NSFileManager.defaultManager fileExistsAtPath:destination.path]);
        printf("Offline IPSW ZIP contracts passed: %u archives plus cancellation. No guest executed.\n", checked);
    }
}
