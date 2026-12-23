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

static NSArray<NSString *> *IPSWRequiredComponents(NSDictionary *record) {
    return record[@"components"] ?: @[@"KernelCache", @"DeviceTree", @"StaticTrustCache",
        @"Cryptex1,SystemTrustCache", @"OS", @"Cryptex1,SystemOS"];
}
static NSString *IPSWRequiredComponentsSummary(NSDictionary *record) {
    return [IPSWRequiredComponents(record) componentsJoinedByString:@", " ];
}

#define IPSW_RANGE_TESTING 1
#import "../firmware/ios/IPSWRangeDownload.inc"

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
        record[@"profile"] = @"ipados-17.7.11-21H461";
        record[@"components"] = IPSWRequiredComponents(record);
        NSError *error = nil; __block atomic_bool cancel; atomic_init(&cancel, false);
        NSDictionary *first = IPSWRangeDownloadComponents(record, output,
            ^BOOL { return atomic_load_explicit(&cancel, memory_order_acquire); },
            ^(__unused NSString *phase, uint64_t done, __unused uint64_t total) {
                if (done >= (64ull << 10)) atomic_store_explicit(&cancel, true, memory_order_release);
            }, &error);
        assert(!first && error && atomic_load_explicit(&cancel, memory_order_acquire));
        NSURL *cache = [[output URLByAppendingPathComponent:@"components" isDirectory:YES] URLByAppendingPathComponent:@".range-cache" isDirectory:YES];
        NSArray *cacheFiles = [NSFileManager.defaultManager contentsOfDirectoryAtURL:cache includingPropertiesForKeys:nil options:0 error:nil];
        NSURL *resume = nil; for (NSURL *entry in cacheFiles) if ([entry.lastPathComponent hasSuffix:@".resume.json"]) { resume = entry; break; }
        assert(resume); NSDictionary *resumeRecord = [NSJSONSerialization JSONObjectWithData:ReadJSON(resume) options:0 error:nil];
        assert([resumeRecord[@"chunks"] count] >= 1 && [resumeRecord[@"bytes"] unsignedLongLongValue] >= (64ull << 10));

        error = nil; atomic_store_explicit(&cancel, false, memory_order_release);
        NSDictionary *receipt = IPSWRangeDownloadComponents(record, output, ^BOOL { return NO; }, nil, &error);
        assert(receipt && !error && [receipt[@"bootable"] isEqual:@NO]);
        assert([receipt[@"components"] count] == 6);
        assert([receipt[@"requiresAEAKeyService"] isEqual:@YES]);
        NSDictionary *manifestInfo = receipt[@"identity"];
        assert([manifestInfo[@"Variant"] isEqual:@"Customer Erase Install (IPSW)"]);
        for (NSString *component in IPSWRequiredComponents(record)) {
            NSDictionary *entry = receipt[@"components"][component];
            NSURL *file = [[output URLByAppendingPathComponent:@"components" isDirectory:YES] URLByAppendingPathComponent:entry[@"file"]];
            NSData *actual = ReadJSON(file);
            assert(actual && [SHA256(actual) isEqual:metadata[@"components"][component][@"sha256"]]);
            if ([component isEqual:@"OS"] || [component isEqual:@"Cryptex1,SystemOS"]) {
                assert([entry[@"container"] isEqual:@"AEA1"] && [entry[@"needsAEAKey"] isEqual:@YES]);
                NSDictionary *aea = entry[@"aeaMetadata"];
                assert([aea[@"com.apple.wkms.fcs-key-url"] containsString:@"wkms-public.apple.com"]);
                assert([aea[@"com.apple.wkms.fcs-response"] containsString:@"wrapped-key"]);
                NSURL *aeaFile = [[output URLByAppendingPathComponent:@"components" isDirectory:YES] URLByAppendingPathComponent:entry[@"aeaMetadataFile"]];
                assert(ReadJSON(aeaFile));
            }
        }
        [IPSWRangeFixtureLock lock]; NSUInteger requestsBeforeRecheck = IPSWRangeFixtureRequests.count; [IPSWRangeFixtureLock unlock];
        error = nil; NSDictionary *again = IPSWRangeDownloadComponents(record, output, ^BOOL { return NO; }, nil, &error);
        [IPSWRangeFixtureLock lock]; NSUInteger requestsAfterRecheck = IPSWRangeFixtureRequests.count; [IPSWRangeFixtureLock unlock];
        assert(again && !error && requestsAfterRecheck > requestsBeforeRecheck);

        NSDictionary *deviceTree = receipt[@"components"][@"DeviceTree"];
        NSURL *treeURL = [[output URLByAppendingPathComponent:@"components" isDirectory:YES] URLByAppendingPathComponent:deviceTree[@"file"]];
        assert([@"corrupt" writeToURL:treeURL atomically:YES encoding:NSUTF8StringEncoding error:nil]);
        error = nil; NSDictionary *repaired = IPSWRangeDownloadComponents(record, output, ^BOOL { return NO; }, nil, &error);
        assert(repaired && !error);
        NSData *repairedTree = ReadJSON(treeURL);
        assert([SHA256(repairedTree) isEqual:metadata[@"components"][@"DeviceTree"][@"sha256"]]);

        NSMutableDictionary *wrongBuild = [record mutableCopy]; wrongBuild[@"build"] = @"WRONG"; error = nil;
        assert(!IPSWRangeDownloadComponents(wrongBuild, output, ^BOOL { return NO; }, nil, &error));
        assert(error && [error.localizedDescription containsString:@"build/version"]);
        printf("%s", @"Selective IPSW Range contract passed: manifest identity, stored/deflate members, CRC, verified chunk resume and recheck. No Apple firmware/key or guest used.\n".UTF8String);
    }
}
