/* Xcode-host contract for the production IPSW Range downloader.
 * Uses a synthetic ZIP only; no Apple keys, firmware, or guest execution. */
#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#import <assert.h>
#import <stdatomic.h>
#import <string.h>

static NSData *IPSWRangeFixtureArchive;
static NSString *IPSWRangeFixtureETag = @"\"synthetic-range-v1\"";
static NSLock *IPSWRangeFixtureLock;
static NSMutableArray<NSString *> *IPSWRangeFixtureRequests;

@interface IPSWRangeTestURLProtocol : NSURLProtocol @end
static Class IPSWRangeTestingURLProtocolClass(void) { return IPSWRangeTestURLProtocol.class; }

#define IPSW_RANGE_TESTING 1
#import "../firmware/ios/IPSWRequiredComponents.inc"
#import "../firmware/ios/IPSWRangeDownload.inc"
#import "../firmware/ios/IPSWLocalStage.inc"

@implementation IPSWRangeTestURLProtocol
+ (BOOL)canInitWithRequest:(NSURLRequest *)request {
    return [request.URL.scheme.lowercaseString isEqual:@"http"] &&
        [request.URL.host.lowercaseString isEqual:@"ipsw-range.test"];
}
+ (NSURLRequest *)canonicalRequestForRequest:(NSURLRequest *)request { return request; }
- (void)startLoading {
    NSString *range = [self.request valueForHTTPHeaderField:@"Range"];
    if (![range hasPrefix:@"bytes="]) {
        [self.client URLProtocol:self didFailWithError:IPSWRangeError(90, @"Fixture requires a byte Range")]; return;
    }
    NSArray<NSString *> *parts = [[range substringFromIndex:6] componentsSeparatedByString:@"-"];
    if (parts.count != 2) { [self.client URLProtocol:self didFailWithError:IPSWRangeError(91, @"Malformed fixture Range")]; return; }
    unsigned long long start = strtoull(parts[0].UTF8String, NULL, 10);
    unsigned long long end = strtoull(parts[1].UTF8String, NULL, 10);
    if (end < start || end >= IPSWRangeFixtureArchive.length) { [self.client URLProtocol:self didFailWithError:IPSWRangeError(92, @"Fixture Range outside archive")]; return; }
    NSUInteger count = (NSUInteger)(end - start + 1);
    NSData *body = [IPSWRangeFixtureArchive subdataWithRange:NSMakeRange((NSUInteger)start, count)];
    [IPSWRangeFixtureLock lock]; [IPSWRangeFixtureRequests addObject:range]; [IPSWRangeFixtureLock unlock];
    NSHTTPURLResponse *response = [[NSHTTPURLResponse alloc] initWithURL:self.request.URL statusCode:206
        HTTPVersion:@"HTTP/1.1" headerFields:@{ @"Content-Range":[NSString stringWithFormat:@"bytes %llu-%llu/%lu", start, end, (unsigned long)IPSWRangeFixtureArchive.length],
            @"Content-Length":[NSString stringWithFormat:@"%lu", (unsigned long)count], @"ETag":IPSWRangeFixtureETag }];
    [self.client URLProtocol:self didReceiveResponse:response cacheStoragePolicy:NSURLCacheStorageNotAllowed];
    [self.client URLProtocol:self didLoadData:body]; [self.client URLProtocolDidFinishLoading:self];
}
- (void)stopLoading {}
@end

static NSData *ReadJSON(NSURL *url) { return [NSData dataWithContentsOfURL:url options:NSDataReadingMappedIfSafe error:nil]; }
static NSString *SHA256(NSData *data) { return IPSWRangeSHA256(data.bytes, data.length); }
static NSString *SHA384(NSData *data) {
    uint8_t digest[CC_SHA384_DIGEST_LENGTH];
    CC_SHA384(data.bytes, (CC_LONG)data.length, digest);
    NSMutableString *text = [NSMutableString stringWithCapacity:CC_SHA384_DIGEST_LENGTH * 2];
    for (unsigned i = 0; i < sizeof(digest); i++) [text appendFormat:@"%02x", digest[i]];
    return text;
}
static NSDictionary *ReadReceipt(NSURL *folder) {
    NSData *data = ReadJSON([folder URLByAppendingPathComponent:@"modern-components.json"]);
    id receipt = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    assert([receipt isKindOfClass:NSDictionary.class]);
    return receipt;
}
static NSMutableDictionary *MutableReceipt(NSDictionary *receipt) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:receipt options:0 error:nil];
    assert(data);
    id result = [NSJSONSerialization JSONObjectWithData:data options:NSJSONReadingMutableContainers error:nil];
    assert([result isKindOfClass:NSMutableDictionary.class]);
    return result;
}

static void CheckStreamingStage(NSURL *archiveURL, NSURL *output, NSDictionary *metadata) {
    NSFileManager *files = NSFileManager.defaultManager;
    assert([files createDirectoryAtURL:output withIntermediateDirectories:YES attributes:nil error:nil]);
    IPSWZIPRead read = ^NSData *(uint64_t offset, uint64_t length, NSError **failure) {
        return IPSWLocalRead(archiveURL, offset, length, failure);
    };
    NSError *error = nil;
    NSDictionary *archive = IPSWZIPOpenArchive(IPSWRangeFixtureArchive.length, read, &error);
    assert(archive && !error);
    NSURL *target = [output URLByAppendingPathComponent:@"verified.bin"];
    for (NSString *role in @[@"KernelCache", @"DeviceTree"]) {
        NSDictionary *component = metadata[@"components"][role];
        NSDictionary *member = IPSWZIPFindMember(archive, read, component[@"path"], &error);
        uint64_t memberOffset = [member[@"data"] unsignedLongLongValue];
        NSData *digest = IPSWRangeDigestData(component[@"sha256"]);
        assert(memberOffset && digest.length == CC_SHA256_DIGEST_LENGTH && !error);
        __block NSUInteger writes = 0;
        assert(IPSWRangeStageMember(archiveURL, memberOffset, target, member, digest, nil,
            ^(uint64_t done, uint64_t total) { assert(done <= total); writes++; }, &error));
        assert(!error && writes >= 2 && [SHA256(ReadJSON(target)) isEqual:component[@"sha256"]]);
        assert([files removeItemAtURL:target error:&error] && !error);

        // Valid ZIP CRC and length are insufficient: mismatched manifest
        // digests fail before anything is visible under the final name.
        NSMutableData *wrongDigest = [digest mutableCopy];
        ((uint8_t *)wrongDigest.mutableBytes)[0] ^= 0x80;
        assert(!IPSWRangeStageMember(archiveURL, memberOffset, target, member, wrongDigest, nil, nil, &error));
        assert(error.code == 35 && ![files fileExistsAtPath:target.path]);
        error = nil;

        // The inverse also fails: a matching digest cannot hide a bad ZIP CRC.
        NSMutableDictionary *wrongCRC = [member mutableCopy];
        wrongCRC[@"crc"] = @([member[@"crc"] unsignedIntValue] ^ 1u);
        assert(!IPSWRangeStageMember(archiveURL, memberOffset, target, wrongCRC, digest, nil, nil, &error));
        assert(error.code == 30 && ![files fileExistsAtPath:target.path]);
        error = nil;

        __block BOOL cancel = NO;
        assert(!IPSWRangeStageMember(archiveURL, memberOffset, target, member, digest,
            ^BOOL { return cancel; }, ^(__unused uint64_t done, __unused uint64_t total) { cancel = YES; }, &error));
        assert(error.code == 25 && ![files fileExistsAtPath:target.path]);
        error = nil;

        if ([member[@"method"] intValue] == 8) {
            for (int delta = -1; delta <= 1; delta += 2) {
                NSMutableDictionary *wrongLength = [member mutableCopy];
                wrongLength[@"compressed"] = @([member[@"compressed"] longLongValue] + delta);
                assert(!IPSWRangeStageMember(archiveURL, memberOffset, target, wrongLength, digest, nil, nil, &error));
                assert(error.code == 29 && ![files fileExistsAtPath:target.path]);
                error = nil;
            }
        }
    }
    NSArray *leftovers = [files contentsOfDirectoryAtURL:output includingPropertiesForKeys:nil options:0 error:&error];
    assert(leftovers && leftovers.count == 0 && !error);
}

int main(int argc, char **argv) {
    @autoreleasepool {
        assert(argc == 3);
        NSURL *fixtures = [NSURL fileURLWithPath:@(argv[1]) isDirectory:YES];
        NSURL *output = [NSURL fileURLWithPath:@(argv[2]) isDirectory:YES];
        IPSWRangeFixtureArchive = [NSData dataWithContentsOfURL:[fixtures URLByAppendingPathComponent:@"modern-range-fixture.ipsw"]];
        assert(IPSWRangeFixtureArchive.length > (256 << 10));
        IPSWRangeFixtureLock = [NSLock new]; IPSWRangeFixtureRequests = [NSMutableArray array];
        NSDictionary *metadata = [NSJSONSerialization JSONObjectWithData:ReadJSON([fixtures URLByAppendingPathComponent:@"fixture.json"]) options:0 error:nil];
        NSMutableDictionary *record = [metadata mutableCopy];
        record[@"url"] = @"http://ipsw-range.test/restore.ipsw";
        record[@"device"] = metadata[@"product"];
        record[@"profile"] = @"ipados-17.7.11-21H461";
        record[@"components"] = IPSWRequiredComponents(record);
        NSError *error = nil; __block atomic_bool cancel; atomic_init(&cancel, false);
        NSDictionary *first = IPSWRangeDownloadComponents(record, output,
            ^BOOL { return atomic_load_explicit(&cancel, memory_order_acquire); },
            ^(__unused NSString *phase, __unused uint64_t done, __unused uint64_t total) {}, &error);
        if (!first || error) fprintf(stderr, "IPSW range fixture initial result=%p error-domain=%s code=%ld description=%s\\n", first,
            error.domain.UTF8String ?: "(nil)", (long)error.code, error.localizedDescription.UTF8String ?: "(nil)");
        assert(first && !error);
        NSURL *cache = [[output URLByAppendingPathComponent:@"components" isDirectory:YES] URLByAppendingPathComponent:@".range-cache" isDirectory:YES];
        NSArray *cacheFiles = [NSFileManager.defaultManager contentsOfDirectoryAtURL:cache includingPropertiesForKeys:nil options:0 error:nil];
        assert(cacheFiles.count == 0);

        error = nil; atomic_store_explicit(&cancel, false, memory_order_release);
        NSDictionary *receipt = IPSWRangeDownloadComponents(record, output, ^BOOL { return NO; }, nil, &error);
        assert(receipt && !error && [receipt[@"bootable"] isEqual:@NO]);
        assert([receipt[@"components"] count] == [metadata[@"components"] count]);
        assert([receipt[@"stagingRevision"] isEqual:@(IPSWRangeStagingRevision)]);
        assert([receipt[@"manifestSHA256"] length] == 64);
        assert(IPSWRangeVerifyReceiptPayload(output, record, ReadReceipt(output),
            ^BOOL { return NO; }, nil));
        assert([receipt[@"appleBootAuthorizationVerified"] isEqual:@NO]);
        assert([receipt[@"requiresAEAKeyService"] isEqual:@YES]);
        NSDictionary *manifestInfo = receipt[@"identity"];
        assert([manifestInfo[@"Variant"] isEqual:@"Customer Erase Install (IPSW)"]);
        for (NSString *component in metadata[@"components"]) {
            NSDictionary *entry = receipt[@"components"][component];
            assert(IPSWRangeReceiptEntryHasCRC(entry));
            NSURL *file = [[output URLByAppendingPathComponent:@"components" isDirectory:YES] URLByAppendingPathComponent:entry[@"file"]];
            NSData *actual = ReadJSON(file);
            assert(actual && [SHA256(actual) isEqual:metadata[@"components"][component][@"sha256"]]);
            if ([component isEqual:@"OS"] || [component isEqual:@"Cryptex1,SystemOS"]) {
                assert([entry[@"container"] isEqual:@"AEA1"] && [entry[@"needsAEAKey"] isEqual:@YES]);
                // Apple's BuildManifest Digest for an AEA1 member is not the
                // raw encrypted container hash. The fixture keeps both values
                // distinct and the receipt must still validate via ZIP CRC.
                assert(![SHA384(actual) isEqual:metadata[@"components"][component][@"manifestSha384"]]);
                assert([SHA384(actual) isEqual:metadata[@"components"][component][@"rawSha384"]]);
                NSData *actualSHA384 = nil;
                NSError *componentError = nil;
                assert(IPSWRangeVerifyReceiptComponent(file, entry,
                    IPSWRangeDigestData(entry[@"manifestDigest"]), ^BOOL { return NO; }, nil,
                    &actualSHA384, &componentError));
                assert(!componentError && actualSHA384.length == CC_SHA384_DIGEST_LENGTH);
                assert([SHA384(actual) isEqual:metadata[@"components"][component][@"rawSha384"]]);
                assert(![actualSHA384 isEqualToData:IPSWRangeDigestData(entry[@"manifestDigest"])]);
                NSMutableDictionary *badComponent = [entry mutableCopy];
                badComponent[@"zipCRC32"] = @([entry[@"zipCRC32"] unsignedIntValue] ^ 1u);
                NSData *failedSHA384 = nil;
                componentError = nil;
                assert(!IPSWRangeVerifyReceiptComponent(file, badComponent,
                    IPSWRangeDigestData(entry[@"manifestDigest"]), ^BOOL { return NO; }, nil,
                    &failedSHA384, &componentError));
                assert(!failedSHA384 && componentError.code == 30);
                NSDictionary *aeaMember = @{ @"name":entry[@"member"], @"size":entry[@"bytes"],
                    @"crc":entry[@"zipCRC32"] };
                NSError *aeaError = nil;
                assert(IPSWRangeVerifyZIPMember(file, aeaMember,
                    IPSWRangeDigestData(entry[@"manifestDigest"]), ^BOOL { return NO; }, &aeaError));
                NSMutableDictionary *badAEA = [aeaMember mutableCopy];
                badAEA[@"crc"] = @([entry[@"zipCRC32"] unsignedIntValue] ^ 1u);
                assert(!IPSWRangeVerifyZIPMember(file, badAEA,
                    IPSWRangeDigestData(entry[@"manifestDigest"]), ^BOOL { return NO; }, &aeaError));
                assert(aeaError.code == 30);
                NSDictionary *aea = entry[@"aeaMetadata"];
                assert([aea[@"com.apple.wkms.fcs-key-url"] containsString:@"wkms-public.apple.com"]);
                assert([aea[@"com.apple.wkms.fcs-response"] containsString:@"wrapped-key"]);
                NSURL *aeaFile = [[output URLByAppendingPathComponent:@"components" isDirectory:YES] URLByAppendingPathComponent:entry[@"aeaMetadataFile"]];
                assert(ReadJSON(aeaFile));
            }
        }
        assert([receipt[@"components"] count] >= IPSWRequiredComponents(record).count);
        assert(receipt[@"components"][@"AOP"] && receipt[@"components"][@"AVE"]);
        assert([receipt[@"personalizationRequiredComponents"] containsObject:@"iBoot"]);
        assert([receipt[@"personalizationRequiredComponents"] containsObject:@"KernelCache"]);
        assert([receipt[@"personalizationRequiredComponents"] containsObject:@"Cryptex1,AppOS"]);
        assert([receipt[@"components"][@"iBoot"][@"requiresImage4"] isEqual:@YES]);
        assert([receipt[@"components"][@"iBoot"][@"manifestDigest"] length] > 0);
        [IPSWRangeFixtureLock lock]; NSUInteger requestsBeforeRecheck = IPSWRangeFixtureRequests.count; [IPSWRangeFixtureLock unlock];
        error = nil; NSDictionary *again = IPSWRangeDownloadComponents(record, output, ^BOOL { return NO; }, nil, &error);
        [IPSWRangeFixtureLock lock]; NSUInteger requestsAfterRecheck = IPSWRangeFixtureRequests.count; [IPSWRangeFixtureLock unlock];
        assert(again && !error && requestsAfterRecheck > requestsBeforeRecheck);

        NSDictionary *deviceTree = receipt[@"components"][@"DeviceTree"];
        NSURL *stagedComponents = [output URLByAppendingPathComponent:@"components" isDirectory:YES];
        NSURL *treeURL = [stagedComponents URLByAppendingPathComponent:deviceTree[@"file"]];
        NSData *originalTree = [NSData dataWithContentsOfURL:treeURL];
        NSMutableData *sameSizeCorruptTree = [originalTree mutableCopy];
        assert(sameSizeCorruptTree.length > 0);
        ((uint8_t *)sameSizeCorruptTree.mutableBytes)[0] ^= 0x80;
        assert(sameSizeCorruptTree.length == originalTree.length);
        assert([sameSizeCorruptTree writeToURL:treeURL atomically:YES]);
        assert(!IPSWRangeVerifyReceiptPayload(output, record, receipt,
            ^BOOL { return NO; }, nil));
        error = nil; NSDictionary *repaired = IPSWRangeDownloadComponents(record, output, ^BOOL { return NO; }, nil, &error);
        assert(repaired && !error);
        NSData *repairedTree = ReadJSON(treeURL);
        assert([SHA256(repairedTree) isEqual:metadata[@"components"][@"DeviceTree"][@"sha256"]]);
        NSDictionary *treeMember = @{ @"name":deviceTree[@"member"], @"size":deviceTree[@"bytes"],
            @"crc":deviceTree[@"zipCRC32"] };
        NSData *treeDigest = IPSWRangeDigestData(deviceTree[@"manifestDigest"]);
        NSError *verifyError = nil;
        NSData *treeTransferDigest = nil;
        assert(IPSWRangeVerifyReceiptComponent(treeURL, deviceTree, treeDigest,
            ^BOOL { return NO; }, nil, &treeTransferDigest, &verifyError));
        NSData *expectedTreeTransferDigest =
            IPSWRangeDigestData(metadata[@"components"][@"DeviceTree"][@"rawSha384"]);
        assert(!verifyError && treeTransferDigest.length == CC_SHA384_DIGEST_LENGTH);
        assert([treeTransferDigest isEqualToData:expectedTreeTransferDigest]);
        assert(![treeTransferDigest isEqualToData:treeDigest]);
        assert(IPSWRangeVerifyZIPMember(treeURL, treeMember, treeDigest, ^BOOL { return NO; }, &verifyError));
        assert(!verifyError);
        assert(!IPSWRangeVerifyZIPMember(treeURL, treeMember, treeDigest, ^BOOL { return YES; }, &verifyError));
        assert(verifyError.code == 25);
        verifyError = nil;
        assert(!IPSWRangeVerifyZIPMember([stagedComponents URLByAppendingPathComponent:@"missing.bin"],
            treeMember, treeDigest, ^BOOL { return NO; }, &verifyError));
        assert(verifyError.code == 26);
        NSURL *corruptTreeURL = [stagedComponents URLByAppendingPathComponent:@"wrong-digest.im4p"];
        assert([sameSizeCorruptTree writeToURL:corruptTreeURL atomically:YES]);
        uint32_t corruptCRC = crc32(0L, sameSizeCorruptTree.bytes, (uInt)sameSizeCorruptTree.length);
        NSDictionary *badDigestMember = @{ @"name":deviceTree[@"member"], @"size":deviceTree[@"bytes"],
            @"crc":@(corruptCRC) };
        verifyError = nil;
        assert(!IPSWRangeVerifyZIPMember(corruptTreeURL, badDigestMember, treeDigest,
            ^BOOL { return NO; }, &verifyError));
        assert(verifyError.code == 35);
        assert([NSFileManager.defaultManager removeItemAtURL:corruptTreeURL error:nil]);

        // A stopped transfer must retain the exact resume chunks. A second
        // call without cancellation reuses them, verifies and publishes once.
        NSURL *fixtureArchiveURL = [fixtures URLByAppendingPathComponent:@"modern-range-fixture.ipsw"];
        IPSWZIPRead fixtureRead = ^NSData *(uint64_t offset, uint64_t length, NSError **readError) {
            return IPSWLocalRead(fixtureArchiveURL, offset, length, readError);
        };
        NSDictionary *fixtureZIP = IPSWZIPOpenArchive(IPSWRangeFixtureArchive.length, fixtureRead, &error);
        assert(fixtureZIP && !error);
        NSDictionary *fixtureTree = IPSWZIPFindMember(fixtureZIP, fixtureRead, deviceTree[@"member"], &error);
        assert(fixtureTree && !error);
        NSURL *interrupted = [output URLByAppendingPathComponent:@"resume-interrupted" isDirectory:YES];
        NSURL *interruptedCache = [interrupted URLByAppendingPathComponent:@".range-cache" isDirectory:YES];
        assert([NSFileManager.defaultManager createDirectoryAtURL:interruptedCache
            withIntermediateDirectories:YES attributes:nil error:nil]);
        NSString *cacheKey = SHA256([fixtureTree[@"name"] dataUsingEncoding:NSUTF8StringEncoding]);
        NSURL *partURL = [interruptedCache URLByAppendingPathComponent:[cacheKey stringByAppendingString:@".zip-part"]];
        NSURL *marksURL = [interruptedCache URLByAppendingPathComponent:[cacheKey stringByAppendingString:@".resume.json"]];
        uint64_t compressedOffset = [fixtureTree[@"data"] unsignedLongLongValue];
        uint64_t compressedBytes = [fixtureTree[@"compressed"] unsignedLongLongValue];
        NSData *compressed = [IPSWRangeFixtureArchive subdataWithRange:NSMakeRange((NSUInteger)compressedOffset,
            (NSUInteger)compressedBytes)];
        assert([compressed writeToURL:partURL atomically:YES]);
        NSMutableDictionary *chunks = [NSMutableDictionary dictionary];
        for (uint64_t at = 0; at < compressedBytes; at += IPSW_RANGE_MEMBER_CHUNK_SIZE) {
            NSUInteger length = (NSUInteger)MIN(IPSW_RANGE_MEMBER_CHUNK_SIZE, compressedBytes - at);
            NSData *chunk = [compressed subdataWithRange:NSMakeRange((NSUInteger)at, length)];
            chunks[[NSString stringWithFormat:@"%llu", (unsigned long long)(at / IPSW_RANGE_MEMBER_CHUNK_SIZE)]] = SHA256(chunk);
        }
        NSDictionary *fixtureArchiveInfo = @{ @"total":@(IPSWRangeFixtureArchive.length),
            @"etag":IPSWRangeFixtureETag };
        NSDictionary *resume = @{ @"member":fixtureTree[@"name"], @"etag":IPSWRangeFixtureETag,
            @"archiveSize":@(IPSWRangeFixtureArchive.length), @"dataOffset":fixtureTree[@"data"],
            @"compressedSize":fixtureTree[@"compressed"], @"crc":fixtureTree[@"crc"], @"chunks":chunks.copy };
        assert([[NSJSONSerialization dataWithJSONObject:resume options:0 error:nil] writeToURL:marksURL atomically:YES]);
        error = nil;
        NSURL *stopped = IPSWRangeFetchMember(record[@"url"], fixtureArchiveInfo, interrupted, fixtureTree,
            treeDigest, ^BOOL { return YES; }, nil, &error);
        assert(!stopped && error.code == 25);
        assert([NSFileManager.defaultManager fileExistsAtPath:partURL.path]);
        assert([NSFileManager.defaultManager fileExistsAtPath:marksURL.path]);
        error = nil;
        NSURL *resumed = IPSWRangeFetchMember(record[@"url"], fixtureArchiveInfo, interrupted, fixtureTree,
            treeDigest, ^BOOL { return NO; }, nil, &error);
        assert(resumed && !error && [resumed.lastPathComponent isEqual:deviceTree[@"file"]]);
        assert([SHA256(ReadJSON(resumed)) isEqual:metadata[@"components"][@"DeviceTree"][@"sha256"]]);
        assert(![NSFileManager.defaultManager fileExistsAtPath:partURL.path]);
        assert(![NSFileManager.defaultManager fileExistsAtPath:marksURL.path]);
        [NSFileManager.defaultManager removeItemAtURL:interrupted error:nil];

        // A completed stage is reusable only when the full selected identity's
        // manifest component set, names and metadata match the receipt.
        NSMutableDictionary *missingOS = MutableReceipt(receipt);
        [missingOS[@"components"] removeObjectForKey:@"OS"];
        assert(!IPSWRangeVerifyReceiptPayload(output, record, missingOS, ^BOOL { return NO; }, nil));
        assert(![IPSWRequiredComponents(record) containsObject:@"iBoot"] && receipt[@"components"][@"iBoot"]);
        NSMutableDictionary *missingManifestExpanded = MutableReceipt(receipt);
        [missingManifestExpanded[@"components"] removeObjectForKey:@"iBoot"];
        [missingManifestExpanded[@"personalizationRequiredComponents"] removeObject:@"iBoot"];
        assert(!IPSWRangeVerifyReceiptPayload(output, record, missingManifestExpanded, ^BOOL { return NO; }, nil));
        NSMutableDictionary *wrongMember = MutableReceipt(receipt);
        wrongMember[@"components"][@"DeviceTree"][@"member"] = [@"Other/" stringByAppendingString:deviceTree[@"file"]];
        assert(!IPSWRangeVerifyReceiptPayload(output, record, wrongMember, ^BOOL { return NO; }, nil));
        // An exact copy at another safe file name still has the original
        // size and CRC; the receipt must name the manifest's expected file.
        NSURL *wrongFileURL = [stagedComponents URLByAppendingPathComponent:@"same-bytes-wrong-name.im4p"];
        assert([repairedTree writeToURL:wrongFileURL atomically:YES]);
        NSMutableDictionary *wrongFile = MutableReceipt(receipt);
        wrongFile[@"components"][@"DeviceTree"][@"file"] = wrongFileURL.lastPathComponent;
        assert(!IPSWRangeVerifyReceiptPayload(output, record, wrongFile, ^BOOL { return NO; }, nil));
        assert([NSFileManager.defaultManager removeItemAtURL:wrongFileURL error:nil]);
        NSMutableDictionary *wrongIdentity = MutableReceipt(receipt);
        wrongIdentity[@"identity"][@"Variant"] = @"Recovery Customer Install";
        assert(!IPSWRangeVerifyReceiptPayload(output, record, wrongIdentity, ^BOOL { return NO; }, nil));

        NSDictionary *osEntry = receipt[@"components"][@"OS"];
        assert([osEntry[@"aeaMetadataFile"] isKindOfClass:NSString.class]);
        NSURL *osSidecar = [stagedComponents URLByAppendingPathComponent:osEntry[@"aeaMetadataFile"]];
        NSData *osSidecarBytes = ReadJSON(osSidecar);
        assert(osSidecarBytes.length > 0);
        assert([NSFileManager.defaultManager removeItemAtURL:osSidecar error:nil]);
        assert(!IPSWRangeVerifyReceiptPayload(output, record, receipt, ^BOOL { return NO; }, nil));
        NSMutableDictionary *modifiedSidecar = [osEntry[@"aeaMetadata"] mutableCopy];
        modifiedSidecar[@"com.apple.wkms.fcs-response"] = @"unrelated synthetic metadata";
        NSData *modifiedBytes = [NSJSONSerialization dataWithJSONObject:modifiedSidecar options:0 error:nil];
        assert([modifiedBytes writeToURL:osSidecar atomically:YES]);
        assert(!IPSWRangeVerifyReceiptPayload(output, record, receipt, ^BOOL { return NO; }, nil));
        assert([osSidecarBytes writeToURL:osSidecar atomically:YES]);
        assert(IPSWRangeVerifyReceiptPayload(output, record, ReadReceipt(output), ^BOOL { return NO; }, nil));

        NSMutableDictionary *wrongBuild = [record mutableCopy]; wrongBuild[@"build"] = @"WRONG"; error = nil;
        assert(!IPSWRangeDownloadComponents(wrongBuild, output, ^BOOL { return NO; }, nil, &error));
        assert(error && [error.localizedDescription containsString:@"build/version"]);

        // Once the manifest identity is accepted, the preparation page can
        // read it even if a later component fails. The failure must also name
        // the component instead of collapsing into a generic CRC error.
        NSMutableDictionary *missingComponent = [record mutableCopy];
        missingComponent[@"components"] = @[@"MissingComponent"];
        missingComponent[@"componentPlan"] = IPSWCompactLinuxComponentPlan;
        NSURL *missingOutput = [output URLByAppendingPathComponent:@"missing-component" isDirectory:YES];
        assert([NSFileManager.defaultManager createDirectoryAtURL:missingOutput
            withIntermediateDirectories:YES attributes:nil error:nil]);
        error = nil;
        assert(!IPSWRangeDownloadComponents(missingComponent, missingOutput, ^BOOL { return NO; }, nil, &error));
        assert(error && [error.localizedDescription containsString:@"MissingComponent"]);
        assert([NSFileManager.defaultManager fileExistsAtPath:
            [missingOutput URLByAppendingPathComponent:@"extracted/BuildManifest.plist"].path]);
        assert(![NSFileManager.defaultManager fileExistsAtPath:
            [missingOutput URLByAppendingPathComponent:@"modern-components.json"].path]);

        // A complete local IPSW uses the same bounded member reader and CRC
        // path as HTTP Range acquisition. It must never issue a network
        // request, and it is staging evidence only, not boot authorization.
        NSMutableDictionary *localRecord = [metadata mutableCopy];
        localRecord[@"device"] = metadata[@"product"];
        localRecord[@"profile"] = @"ipados-17.7.11-21H461";
        localRecord[@"components"] = IPSWRequiredComponents(localRecord);
        localRecord[@"name"] = @"iPad Pro (fixture)";
        NSArray *catalog = @[localRecord.copy];
        localRecord[@"name"] = @"iPhoneOS-3.1.3.ipsw";
        NSURL *localArchive = [fixtures URLByAppendingPathComponent:@"modern-range-fixture.ipsw"];
        NSURL *localOutput = [output URLByAppendingPathComponent:@"local-stage" isDirectory:YES];
        assert([NSFileManager.defaultManager createDirectoryAtURL:localOutput withIntermediateDirectories:YES attributes:nil error:nil]);
        CheckStreamingStage(localArchive, [output URLByAppendingPathComponent:@"member-streaming" isDirectory:YES], metadata);
        [IPSWRangeFixtureLock lock]; NSUInteger requestsBeforeLocal = IPSWRangeFixtureRequests.count; [IPSWRangeFixtureLock unlock];
        __block NSUInteger localProgressCalls = 0;
        NSDictionary *resolvedRecord = nil;
        error = nil;
        NSDictionary *localReceipt = IPSWStageLocalArchive(localArchive, localRecord, localOutput, catalog,
            ^BOOL { return NO; }, ^(NSString *phase, uint64_t done, uint64_t total) {
                assert(phase.length && done <= total); localProgressCalls++;
            }, &resolvedRecord, &error);
        assert(localReceipt && !error && localProgressCalls > 0);
        assert([localReceipt[@"source"] isEqual:@"local-ipsw"]);
        assert([localReceipt[@"bootable"] isEqual:@NO]);
        assert([localReceipt[@"appleBootAuthorizationVerified"] isEqual:@NO]);
        assert(localReceipt[@"components"][@"AOP"] && localReceipt[@"components"][@"AVE"]);
        assert([localReceipt[@"components"] count] == [metadata[@"components"] count]);
        assert(IPSWRangeVerifyReceiptPayload(localOutput, localRecord, ReadReceipt(localOutput),
            ^BOOL { return NO; }, nil));
        assert(resolvedRecord && [resolvedRecord[@"device"] isEqual:@"iPad7,1"] &&
            [resolvedRecord[@"board"] isEqual:@"j120ap"] && [resolvedRecord[@"build"] isEqual:@"21H461"]);
        assert([resolvedRecord[@"name"] isEqual:@"iPad Pro (fixture)"]);
        NSURL *localReceiptFile = [localOutput URLByAppendingPathComponent:@"modern-components.json"];
        assert(ReadJSON(localReceiptFile));
        NSURL *extractedManifest = [localOutput URLByAppendingPathComponent:@"extracted/BuildManifest.plist"];
        NSData *manifestCopyData = ReadJSON(extractedManifest);
        assert(manifestCopyData.length > 0 && [SHA256(manifestCopyData) isEqual:localReceipt[@"manifestSHA256"]]);
        NSMutableData *divergentManifest = [manifestCopyData mutableCopy];
        ((uint8_t *)divergentManifest.mutableBytes)[0] ^= 0x80;
        assert([divergentManifest writeToURL:extractedManifest atomically:YES]);
        assert(!IPSWRangeVerifyReceiptPayload(localOutput, localRecord, localReceipt, ^BOOL { return NO; }, nil));
        error = nil;
        NSDictionary *restagedLocalReceipt = IPSWStageLocalArchive(localArchive, localRecord, localOutput, catalog,
            ^BOOL { return NO; }, nil, NULL, &error);
        assert(restagedLocalReceipt && !error);
        assert([SHA256(ReadJSON(extractedManifest)) isEqual:restagedLocalReceipt[@"manifestSHA256"]]);
        assert(IPSWRangeVerifyReceiptPayload(localOutput, localRecord, ReadReceipt(localOutput), ^BOOL { return NO; }, nil));
        NSURL *localComponents = [localOutput URLByAppendingPathComponent:@"components" isDirectory:YES];
        for (NSString *component in metadata[@"components"]) {
            NSDictionary *entry = localReceipt[@"components"][component];
            assert(IPSWRangeReceiptEntryHasCRC(entry));
            NSURL *file = [localComponents URLByAppendingPathComponent:entry[@"file"]];
            NSData *actual = ReadJSON(file);
            assert(actual && [SHA256(actual) isEqual:metadata[@"components"][component][@"sha256"]]);
            id sidecar = receipt[@"components"][component][@"aeaMetadataFile"];
            if (sidecar) {
                assert([entry[@"aeaMetadataFile"] isEqual:sidecar]);
                NSData *localMetadata = ReadJSON([localComponents URLByAppendingPathComponent:sidecar]);
                NSData *rangeMetadata = ReadJSON([stagedComponents URLByAppendingPathComponent:sidecar]);
                assert(localMetadata.length && rangeMetadata.length);
                id localJSON = [NSJSONSerialization JSONObjectWithData:localMetadata options:0 error:nil];
                id rangeJSON = [NSJSONSerialization JSONObjectWithData:rangeMetadata options:0 error:nil];
                assert([localJSON isKindOfClass:NSDictionary.class] && [localJSON isEqual:rangeJSON]);
            }
        }
        [IPSWRangeFixtureLock lock]; NSUInteger requestsAfterLocal = IPSWRangeFixtureRequests.count; [IPSWRangeFixtureLock unlock];
        assert(requestsAfterLocal == requestsBeforeLocal);

        // An explicit board mismatch is a hard error; no broad product match
        // may silently stage bytes for a different board.
        NSMutableDictionary *wrongBoard = [localRecord mutableCopy]; wrongBoard[@"board"] = @"wrongap";
        NSURL *wrongOutput = [output URLByAppendingPathComponent:@"local-wrong-board" isDirectory:YES];
        assert([NSFileManager.defaultManager createDirectoryAtURL:wrongOutput withIntermediateDirectories:YES attributes:nil error:nil]);
        error = nil; NSDictionary *wrongBoardResult = IPSWStageLocalArchive(localArchive, wrongBoard, wrongOutput, catalog,
            ^BOOL { return NO; }, nil, NULL, &error);
        assert(!wrongBoardResult && error);

        // An old IPSW is outside the modern staging route. It is a clean
        // no-op so the existing legacy preparation pipeline remains owner of
        // those inputs.
        NSMutableDictionary *legacyRecord = [@{ @"device":@"iPod5,1", @"board":@"n42ap",
            @"version":@"6.1.3", @"build":@"10B329", @"profile":@"legacy-fixture" } mutableCopy];
        NSURL *legacyArchive = [fixtures URLByAppendingPathComponent:@"legacy-range-fixture.ipsw"];
        NSURL *legacyOutput = [output URLByAppendingPathComponent:@"local-legacy" isDirectory:YES];
        assert([NSFileManager.defaultManager createDirectoryAtURL:legacyOutput withIntermediateDirectories:YES attributes:nil error:nil]);
        error = nil; NSDictionary *legacyResult = IPSWStageLocalArchive(legacyArchive, legacyRecord, legacyOutput, @[],
            ^BOOL { return NO; }, nil, NULL, &error);
        assert(!legacyResult && !error);

        // A catalog-selected modern target must never return that same
        // no-op (and route to legacy extraction), even without a pinned hash.
        NSMutableDictionary *selectedModern = [localRecord mutableCopy];
        [selectedModern removeObjectForKey:@"buildManifestSHA256"];
        NSURL *mismatchOutput = [output URLByAppendingPathComponent:@"local-modern-with-legacy-archive" isDirectory:YES];
        assert(!IPSWStageLocalArchive(legacyArchive, selectedModern, mismatchOutput, catalog,
            ^BOOL { return NO; }, nil, NULL, &error));
        assert([error.domain isEqual:IPSWRangeErrorDomain] && error.code == 40);
        assert(![NSFileManager.defaultManager fileExistsAtPath:
            [mismatchOutput URLByAppendingPathComponent:@"modern-components.json"].path]);

        // A plain document import starts with no catalog metadata. A clean
        // no-op lets the established extractor handle Restore.plist-only IPSWs.
        NSURL *restoreOnly = [fixtures URLByAppendingPathComponent:@"legacy-restore-only.ipsw"];
        NSURL *restoreOutput = [output URLByAppendingPathComponent:@"local-legacy-restore" isDirectory:YES];
        assert(!IPSWStageLocalArchive(restoreOnly, @{}, restoreOutput, @[], ^BOOL { return NO; }, nil, NULL, &error));
        assert(!error && ![NSFileManager.defaultManager fileExistsAtPath:restoreOutput.path]);
        assert(!IPSWStageLocalArchive(restoreOnly, localRecord, restoreOutput, catalog, ^BOOL { return NO; }, nil, NULL, &error));
        assert([error.domain isEqual:IPSWRangeErrorDomain] && error.code == IPSWZIPMissingMember);

        // Restore.plist must not hide an invalid or ambiguous BuildManifest.
        for (NSString *name in @[@"legacy-invalid-buildmanifest.ipsw", @"legacy-duplicate-buildmanifest.ipsw"]) {
            NSURL *badArchive = [fixtures URLByAppendingPathComponent:name];
            NSURL *badOutput = [output URLByAppendingPathComponent:[@"local-" stringByAppendingString:name] isDirectory:YES];
            error = nil;
            assert(!IPSWStageLocalArchive(badArchive, @{}, badOutput, @[], ^BOOL { return NO; }, nil, NULL, &error));
            assert(error && !([error.domain isEqual:IPSWRangeErrorDomain] && error.code == IPSWZIPMissingMember));
        }
        printf("%s", @"Selective IPSW Range contract passed: streaming stored and deflate members, digest and CRC mismatch, truncation, trailing bytes, cancellation, receipt recovery, identity binding, AEA metadata and legacy routing. No Apple firmware/key or guest used.\n".UTF8String);
    }
}
