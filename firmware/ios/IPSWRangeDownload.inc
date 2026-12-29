// GPL-2.0-or-later. Selective IPSW member acquisition and verification.
// The bounded ZIP parser works on either Apple CDN ranges or a local archive.
// AEA decryption, ESP generation, and boot authorization are separate stages.
#import <zlib.h>
#import <CommonCrypto/CommonDigest.h>
#import <errno.h>
#import <fcntl.h>
#import <limits.h>
#import <stdint.h>
#import <stdio.h>
#import <stdlib.h>
#import <string.h>
#import <sys/stat.h>
#import <unistd.h>

#if IPSW_RANGE_TESTING
static Class IPSWRangeTestingURLProtocolClass(void);
#define IPSW_RANGE_MEMBER_CHUNK_SIZE (64ull << 10)
#else
#define IPSW_RANGE_MEMBER_CHUNK_SIZE (32ull << 20)
#endif

static const NSUInteger IPSWRangeManifestHashRevision = 2;
static const NSUInteger IPSWRangeStagingRevision = 4;
static const uint64_t IPSWManifestMaximumSize = 16ull << 20;
static const uint64_t IPSWMemberMaximumSize = 64ull << 30;
typedef NSData *(^IPSWZIPRead)(uint64_t, uint64_t, NSError **);
static NSString *IPSWRangeSHA256(const void *bytes, size_t length);

static BOOL IPSWRangeAppleURL(NSURL *url) {
#if IPSW_RANGE_TESTING
    if ([url.scheme.lowercaseString isEqual:@"http"] && [url.host.lowercaseString isEqual:@"ipsw-range.test"]) return YES;
#endif
    static NSSet *hosts; static dispatch_once_t once;
    dispatch_once(&once, ^{ hosts = [NSSet setWithArray:@[@"secure-appldnld.apple.com", @"appldnld.apple.com",
        @"updates.cdn-apple.com", @"updates-http.cdn-apple.com", @"swcdn.apple.com"]]; });
    return [url.scheme.lowercaseString isEqual:@"https"] && [hosts containsObject:url.host.lowercaseString] &&
        !url.user && !url.password && (!url.port || url.port.integerValue == 443) && !url.fragment;
}

static uint16_t IPSWRangeU16(const uint8_t *p) { return (uint16_t)p[0] | ((uint16_t)p[1] << 8); }
static uint32_t IPSWRangeU32(const uint8_t *p) { return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24); }
static uint64_t IPSWRangeU64(const uint8_t *p) { return (uint64_t)IPSWRangeU32(p) | ((uint64_t)IPSWRangeU32(p + 4) << 32); }

@interface IPSWRangeWaiter : NSObject <NSURLSessionDataDelegate>
@property(nonatomic, strong) dispatch_semaphore_t semaphore;
@property(nonatomic, strong) NSMutableData *data;
@property(nonatomic, strong) NSURLResponse *response;
@property(nonatomic, strong) NSError *error;
@property(nonatomic, copy) NSString *etag;
@property(nonatomic) BOOL redirectRejected;
@end
@implementation IPSWRangeWaiter
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
    willPerformHTTPRedirection:(NSHTTPURLResponse *)response newRequest:(NSURLRequest *)request
    completionHandler:(void (^)(NSURLRequest *))completionHandler {
    NSURL *url = request.URL;
    completionHandler(IPSWRangeAppleURL(url) ? request : nil);
}
- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)task
    didReceiveResponse:(NSURLResponse *)response completionHandler:(void (^)(NSURLSessionResponseDisposition))completionHandler {
    self.response = response;
    if (![response isKindOfClass:NSHTTPURLResponse.class] || !IPSWRangeAppleURL(response.URL)) {
        self.error = [NSError errorWithDomain:@"IPSWRange" code:1 userInfo:@{NSLocalizedDescriptionKey:@"IPSW range response is not from an allowed Apple CDN"}];
        completionHandler(NSURLSessionResponseCancel); return;
    }
    for (id key in [(NSHTTPURLResponse *)response allHeaderFields]) {
        if ([key isKindOfClass:NSString.class] && [(NSString *)key caseInsensitiveCompare:@"ETag"] == NSOrderedSame) {
            id value = [(NSHTTPURLResponse *)response allHeaderFields][key];
            if ([value isKindOfClass:NSString.class]) self.etag = value;
            break;
        }
    }
    completionHandler(NSURLSessionResponseAllow);
}
- (void)URLSession:(NSURLSession *)session dataTask:(NSURLSessionDataTask *)task didReceiveData:(NSData *)data {
    if (self.data.length + data.length > (64ull << 20)) {
        self.error = [NSError errorWithDomain:@"IPSWRange" code:2 userInfo:@{NSLocalizedDescriptionKey:@"IPSW metadata range exceeded its limit"}];
        [task cancel]; return;
    }
    [self.data appendData:data];
}
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task didCompleteWithError:(NSError *)error {
    if (error && !self.error) self.error = error;
    dispatch_semaphore_signal(self.semaphore);
}
@end

static NSString *const IPSWRangeErrorDomain = @"IPSWRange";
static const NSInteger IPSWZIPMissingMember = 20;
static NSError *IPSWRangeError(NSInteger code, NSString *message) {
    return [NSError errorWithDomain:IPSWRangeErrorDomain code:code userInfo:@{NSLocalizedDescriptionKey:message ?: @"IPSW range request failed"}];
}

static NSError *IPSWRangeComponentError(NSString *component, NSString *member, NSError *underlying) {
    if (!underlying) underlying = IPSWRangeError(36, @"IPSW component processing failed");
    NSString *name = member.length ? member : @"未知文件";
    NSString *message = [NSString stringWithFormat:@"Apple 组件 %@（%@）失败：%@",
        component.length ? component : @"未知组件", name,
        underlying.localizedDescription ?: @"IPSW component processing failed"];
    return [NSError errorWithDomain:underlying.domain code:underlying.code userInfo:@{
        NSLocalizedDescriptionKey: message, NSUnderlyingErrorKey: underlying }];
}

static BOOL IPSWRangeMemberPathUsesAEA(NSString *name) {
    return [[name pathExtension].lowercaseString isEqual:@"aea"];
}

static BOOL IPSWRangeEntryUsesAEA(NSDictionary *entry) {
    id member = entry[@"member"];
    BOOL pathUsesAEA = ([member isKindOfClass:NSString.class] && IPSWRangeMemberPathUsesAEA(member));
    if (!pathUsesAEA) {
        id file = entry[@"file"];
        pathUsesAEA = [file isKindOfClass:NSString.class] && IPSWRangeMemberPathUsesAEA(file);
    }
    if (!pathUsesAEA) return NO;
    id container = entry[@"container"];
    return [container isEqual:@"AEA1"];
}

static BOOL IPSWRangeShouldDiscardResume(NSError *error) {
    if (![[error domain] isEqual:IPSWRangeErrorDomain]) return NO;
    NSInteger code = error.code;
    return code == 29 || code == 30 || code == 35;
}

static NSData *IPSWRangeFetch(NSURL *url, uint64_t start, uint64_t length, uint64_t expectedTotal,
    NSString *etag, BOOL (^canceled)(void), uint64_t *actualTotal, NSString **actualETag, NSError **error) {
    if (!IPSWRangeAppleURL(url) || !length || length > (64ull << 20) || start > UINT64_MAX - length) {
        if (error) *error = IPSWRangeError(3, @"Invalid or oversized Apple IPSW range"); return nil;
    }
    if (canceled && canceled()) { if (error) *error = IPSWRangeError(4, @"IPSW component download cancelled"); return nil; }
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:url cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:150];
    [request setValue:[NSString stringWithFormat:@"bytes=%llu-%llu", (unsigned long long)start, (unsigned long long)(start + length - 1)] forHTTPHeaderField:@"Range"];
    [request setValue:@"identity" forHTTPHeaderField:@"Accept-Encoding"];
    if (etag.length) [request setValue:etag forHTTPHeaderField:@"If-Range"];
    IPSWRangeWaiter *waiter = [IPSWRangeWaiter new]; waiter.semaphore = dispatch_semaphore_create(0); waiter.data = [NSMutableData dataWithCapacity:(NSUInteger)length];
    NSOperationQueue *queue = [NSOperationQueue new]; queue.maxConcurrentOperationCount = 1;
    NSURLSessionConfiguration *configuration = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    configuration.requestCachePolicy = NSURLRequestReloadIgnoringLocalCacheData; configuration.URLCache = nil;
#if IPSW_RANGE_TESTING
    Class testProtocol = IPSWRangeTestingURLProtocolClass();
    configuration.protocolClasses = testProtocol ? @[testProtocol] : @[];
#endif
    NSURLSession *session = [NSURLSession sessionWithConfiguration:configuration delegate:waiter delegateQueue:queue];
    NSURLSessionDataTask *task = [session dataTaskWithRequest:request]; [task resume];
    BOOL canceledRequest = NO;
    CFTimeInterval startedAt = CACurrentMediaTime();
    long result = 0;
    for (;;) {
        if (canceled && canceled()) { canceledRequest = YES; [task cancel]; }
        result = dispatch_semaphore_wait(waiter.semaphore, dispatch_time(DISPATCH_TIME_NOW, 250 * NSEC_PER_MSEC));
        if (result == 0) break;
        if (canceledRequest) { [session invalidateAndCancel]; if (error) *error = IPSWRangeError(4, @"IPSW component download cancelled"); return nil; }
        // Absolute timeout is independent of repeated cancellation polling.
        static const NSTimeInterval maximumWait = 160.0;
        if (CACurrentMediaTime() - startedAt > maximumWait) { [task cancel]; [session invalidateAndCancel]; if (error) *error = IPSWRangeError(5, @"Apple CDN range request timed out"); return nil; }
    }
    [session finishTasksAndInvalidate];
    if (waiter.error) { if (error) *error = waiter.error; return nil; }
    NSHTTPURLResponse *response = (NSHTTPURLResponse *)waiter.response;
    if (response.statusCode != 206) {
        if (error) *error = IPSWRangeError(6, response.statusCode == 200 ? @"Apple CDN ignored the HTTP Range request" : [NSString stringWithFormat:@"Apple CDN returned HTTP %ld for IPSW range", (long)response.statusCode]);
        return nil;
    }
    NSString *contentRange = response.allHeaderFields[@"Content-Range"] ?: response.allHeaderFields[@"Content-range"];
    NSString *prefix = [NSString stringWithFormat:@"bytes %llu-%llu/", (unsigned long long)start, (unsigned long long)(start + length - 1)];
    if (![contentRange hasPrefix:prefix] || waiter.data.length != length) {
        if (error) *error = IPSWRangeError(7, @"Apple CDN Content-Range or body length did not match request"); return nil;
    }
    NSString *totalText = [contentRange substringFromIndex:prefix.length];
    NSScanner *scanner = [NSScanner scannerWithString:totalText]; unsigned long long parsedTotal = 0;
    if (![scanner scanUnsignedLongLong:&parsedTotal] || !scanner.isAtEnd) {
        if (error) *error = IPSWRangeError(8, @"Apple CDN Content-Range total size is malformed"); return nil;
    }
    id contentLength = response.allHeaderFields[@"Content-Length"] ?: response.allHeaderFields[@"content-length"];
    if ([contentLength respondsToSelector:@selector(longLongValue)] && [contentLength longLongValue] != (long long)length) {
        if (error) *error = IPSWRangeError(7, @"Apple CDN Content-Length did not match the requested range"); return nil;
    }
    uint64_t total = parsedTotal;
    if (!total || total > (64ull << 30) || start + length > total || (expectedTotal && total != expectedTotal)) {
        if (error) *error = IPSWRangeError(8, @"The Apple IPSW archive changed during range acquisition"); return nil;
    }
    if (etag.length && waiter.etag.length && ![etag isEqual:waiter.etag]) {
        if (error) *error = IPSWRangeError(9, @"Apple CDN IPSW ETag changed during range acquisition"); return nil;
    }
    if (actualTotal) *actualTotal = total; if (actualETag) *actualETag = waiter.etag;
    return waiter.data;
}

static NSDictionary *IPSWRangeMember(NSString *name, const uint8_t *p, NSUInteger remaining, NSError **error) {
    if (remaining < 46 || IPSWRangeU32(p) != 0x02014b50) return nil;
    uint16_t nameLength = IPSWRangeU16(p + 28), extraLength = IPSWRangeU16(p + 30), commentLength = IPSWRangeU16(p + 32);
    uint64_t recordLength = 46ull + nameLength + extraLength + commentLength;
    if (recordLength > remaining || nameLength == 0) { if (error) *error = IPSWRangeError(11, @"Malformed IPSW ZIP central directory entry"); return nil; }
    NSData *targetName = [name dataUsingEncoding:NSUTF8StringEncoding];
    if (targetName.length != nameLength || memcmp(p + 46, targetName.bytes, nameLength) != 0)
        return @{ @"name":@"", @"recordLength":@(recordLength) };
    NSString *entryName = [[NSString alloc] initWithBytes:p + 46 length:nameLength encoding:NSUTF8StringEncoding];
    if (!entryName) { if (error) *error = IPSWRangeError(12, @"IPSW ZIP entry name is not valid UTF-8"); return nil; }
    uint16_t flags = IPSWRangeU16(p + 8), method = IPSWRangeU16(p + 10);
    if ((flags & 1) || (flags & 0x40) || (method != 0 && method != 8)) { if (error) *error = IPSWRangeError(10, [NSString stringWithFormat:@"Unsupported encrypted/ZIP method for %@", name]); return nil; }
    uint32_t crc = IPSWRangeU32(p + 16); uint64_t compressed = IPSWRangeU32(p + 20), uncompressed = IPSWRangeU32(p + 24), header = IPSWRangeU32(p + 42);
    NSUInteger extra = 46 + nameLength, end = extra + extraLength; BOOL zip64 = compressed == UINT32_MAX || uncompressed == UINT32_MAX || header == UINT32_MAX;
    if (zip64) {
        BOOL found = NO;
        for (NSUInteger at = extra; at + 4 <= end; ) { uint16_t id = IPSWRangeU16(p + at), len = IPSWRangeU16(p + at + 2); at += 4; if (at + len > end) break;
            if (id == 1) { NSUInteger value = at; if (uncompressed == UINT32_MAX) { if (value + 8 > at + len) break; uncompressed = IPSWRangeU64(p + value); value += 8; }
                if (compressed == UINT32_MAX) { if (value + 8 > at + len) break; compressed = IPSWRangeU64(p + value); value += 8; }
                if (header == UINT32_MAX) { if (value + 8 > at + len) break; header = IPSWRangeU64(p + value); } found = YES; break; } at += len; }
        if (!found) { if (error) *error = IPSWRangeError(13, @"IPSW ZIP64 entry is missing its 64-bit size fields"); return nil; }
    }
    if ([entryName isEqual:name]) return @{ @"name":entryName, @"flags":@(flags), @"method":@(method), @"crc":@(crc), @"compressed":@(compressed), @"size":@(uncompressed), @"header":@(header), @"recordLength":@(recordLength) };
    return @{ @"name":entryName, @"recordLength":@(recordLength) };
}

static NSDictionary *IPSWZIPOpenArchive(uint64_t total, IPSWZIPRead read, NSError **error) {
    if (total < 22 || total > (64ull << 30)) { if (error) *error = IPSWRangeError(14, @"IPSW ZIP size is outside the supported bounds"); return nil; }
    uint64_t tailLength = MIN(total, 65535ull + 22); NSData *tail = read(total - tailLength, tailLength, error); if (!tail) return nil;
    const uint8_t *bytes = tail.bytes; NSInteger eocd = -1;
    if (tail.length >= 22) for (NSInteger i = (NSInteger)tail.length - 22; i >= 0; i--) if (IPSWRangeU32(bytes + i) == 0x06054b50 && (uint64_t)i + 22 + IPSWRangeU16(bytes + i + 20) <= tail.length) { eocd = i; break; }
    if (eocd < 0) { if (error) *error = IPSWRangeError(14, @"IPSW ZIP end record was not found"); return nil; }
    if (IPSWRangeU16(bytes + eocd + 4) != 0 || IPSWRangeU16(bytes + eocd + 6) != 0 ||
        IPSWRangeU16(bytes + eocd + 8) != IPSWRangeU16(bytes + eocd + 10)) {
        if (error) *error = IPSWRangeError(15, @"Multi-disk IPSW ZIP archives are not supported"); return nil;
    }
    uint64_t expectedEntries = IPSWRangeU16(bytes + eocd + 10);
    uint64_t cdSize = IPSWRangeU32(bytes + eocd + 12), cdOffset = IPSWRangeU32(bytes + eocd + 16);
    if (cdSize == UINT32_MAX || cdOffset == UINT32_MAX ||
        IPSWRangeU16(bytes + eocd + 8) == UINT16_MAX || IPSWRangeU16(bytes + eocd + 10) == UINT16_MAX) {
        if (eocd < 20 || IPSWRangeU32(bytes + eocd - 20) != 0x07064b50 || IPSWRangeU32(bytes + eocd - 16) != 0 || IPSWRangeU32(bytes + eocd - 4) != 1) { if (error) *error = IPSWRangeError(15, @"IPSW ZIP64 locator is missing or multi-disk"); return nil; }
        uint64_t zOffset = IPSWRangeU64(bytes + eocd - 12); NSData *z = read(zOffset, 56, error); if (!z || z.length < 56 || IPSWRangeU32(z.bytes) != 0x06064b50) { if (error && !*error) *error = IPSWRangeError(16, @"IPSW ZIP64 end record is invalid"); return nil; }
        if (IPSWRangeU32((const uint8_t *)z.bytes + 16) != 0 || IPSWRangeU32((const uint8_t *)z.bytes + 20) != 0 ||
            IPSWRangeU64((const uint8_t *)z.bytes + 24) != IPSWRangeU64((const uint8_t *)z.bytes + 32)) {
            if (error) *error = IPSWRangeError(15, @"Multi-disk ZIP64 IPSW archives are not supported"); return nil;
        }
        expectedEntries = IPSWRangeU64((const uint8_t *)z.bytes + 32);
        cdSize = IPSWRangeU64((const uint8_t *)z.bytes + 40); cdOffset = IPSWRangeU64((const uint8_t *)z.bytes + 48);
    }
    if (!cdSize || cdSize > (16ull << 20) || cdOffset > total || cdSize > total - cdOffset) { if (error) *error = IPSWRangeError(17, @"IPSW central directory size or offset is invalid"); return nil; }
    NSData *central = read(cdOffset, cdSize, error); if (!central) return nil;
    return @{ @"entries":@(expectedEntries), @"central":central, @"centralOffset":@(cdOffset) };
}

static NSDictionary *IPSWZIPFindMember(NSDictionary *archive, IPSWZIPRead read, NSString *name, NSError **error) {
    uint64_t cdOffset = [archive[@"centralOffset"] unsignedLongLongValue];
    NSData *central = archive[@"central"];
    uint64_t expectedEntries = [archive[@"entries"] unsignedLongLongValue];
    const uint8_t *p = central.bytes; NSUInteger at = 0; uint64_t parsedEntries = 0; NSDictionary *found = nil;
    while (at + 46 <= central.length && IPSWRangeU32(p + at) == 0x02014b50) { NSDictionary *entry = IPSWRangeMember(name, p + at, central.length - at, error); if (!entry) return nil;
        if ([entry[@"name"] isEqual:name]) { if (found) { if (error) *error = IPSWRangeError(18, @"IPSW ZIP contains a duplicate required member"); return nil; } found = entry; }
        NSUInteger step = [entry[@"recordLength"] unsignedIntegerValue]; if (!step || step > central.length - at) { if (error) *error = IPSWRangeError(19, @"IPSW central directory entry extends past its range"); return nil; } at += step; parsedEntries++;
    }
    if (parsedEntries != expectedEntries || at != central.length) { if (error) *error = IPSWRangeError(19, @"IPSW central directory record count/length is inconsistent"); return nil; }
    if (!found) { if (error) *error = IPSWRangeError(IPSWZIPMissingMember, [NSString stringWithFormat:@"IPSW is missing required member %@", name]); return nil; }
    uint64_t compressed = [found[@"compressed"] unsignedLongLongValue], size = [found[@"size"] unsignedLongLongValue];
    if (!compressed || !size || compressed > IPSWMemberMaximumSize || size > IPSWMemberMaximumSize ||
        ([found[@"method"] intValue] == 0 && compressed != size)) {
        if (error) *error = IPSWRangeError(39, @"IPSW component sizes are inconsistent or outside the safety bounds"); return nil;
    }
    uint64_t header = [found[@"header"] unsignedLongLongValue];
    if (header > cdOffset || cdOffset - header < 30) { if (error) *error = IPSWRangeError(22, @"IPSW local header overlaps the central directory"); return nil; }
    NSData *localFixed = read(header, 30, error);
    if (!localFixed || localFixed.length != 30 || IPSWRangeU32(localFixed.bytes) != 0x04034b50) { if (error && !*error) *error = IPSWRangeError(21, @"IPSW ZIP local header is invalid"); return nil; }
    const uint8_t *fixed = localFixed.bytes; uint16_t localNameLength = IPSWRangeU16(fixed + 26), localExtraLength = IPSWRangeU16(fixed + 28);
    if (!localNameLength || localNameLength > 4096 || IPSWRangeU16(fixed + 6) != [found[@"flags"] unsignedShortValue] ||
        IPSWRangeU16(fixed + 8) != [found[@"method"] unsignedShortValue]) { if (error) *error = IPSWRangeError(21, @"IPSW ZIP local and central headers disagree"); return nil; }
    uint64_t localLength = 30ull + localNameLength + localExtraLength;
    if (localLength > cdOffset - header) { if (error) *error = IPSWRangeError(22, @"IPSW local header exceeds archive bounds"); return nil; }
    NSData *local = read(header + 30, localNameLength, error);
    NSData *expectedName = [name dataUsingEncoding:NSUTF8StringEncoding];
    if (!local || local.length != localNameLength || expectedName.length != localNameLength ||
        memcmp(local.bytes, expectedName.bytes, localNameLength) != 0) { if (error && !*error) *error = IPSWRangeError(21, @"IPSW ZIP local entry name disagrees with central directory"); return nil; }
    uint64_t dataOffset = header + localLength;
    if ([found[@"compressed"] unsignedLongLongValue] > cdOffset - dataOffset) { if (error) *error = IPSWRangeError(22, @"IPSW member range exceeds archive bounds"); return nil; }
    NSMutableDictionary *result = [found mutableCopy]; result[@"data"] = @(dataOffset); return result;
}

// Keep the CDN path on the same bounded ZIP implementation. The archive
// dictionary retains the ETag and total because member range downloads use
// those values for resume and archive-change detection.
static NSDictionary *IPSWRangeOpenArchive(NSURL *url, BOOL (^canceled)(void), NSError **error) {
    uint64_t total = 0; NSString *etag = nil;
    if (!IPSWRangeFetch(url, 0, 1, 0, nil, canceled, &total, &etag, error)) return nil;
    IPSWZIPRead read = ^NSData *(uint64_t offset, uint64_t length, NSError **readError) {
        return IPSWRangeFetch(url, offset, length, total, etag, canceled, NULL, NULL, readError);
    };
    NSDictionary *baseArchive = IPSWZIPOpenArchive(total, read, error);
    if (!baseArchive) return nil;
    NSMutableDictionary *archive = [baseArchive mutableCopy];
    archive[@"total"] = @(total); archive[@"etag"] = etag ?: @"";
    return archive;
}

static NSDictionary *IPSWRangeFindMember(NSURL *url, NSDictionary *archive, NSString *name,
    BOOL (^canceled)(void), NSError **error) {
    uint64_t total = [archive[@"total"] unsignedLongLongValue]; NSString *etag = archive[@"etag"];
    IPSWZIPRead read = ^NSData *(uint64_t offset, uint64_t length, NSError **readError) {
        return IPSWRangeFetch(url, offset, length, total, etag, canceled, NULL, NULL, readError);
    };
    return IPSWZIPFindMember(archive, read, name, error);
}

static NSString *IPSWRangeSafeFileName(NSString *name) {
    if (!name.length || [name hasPrefix:@"/"] || [name containsString:@"\\"] || [name containsString:@":"] || [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) return nil;
    for (NSString *part in name.pathComponents) if ([part isEqual:@"."] || [part isEqual:@".."] || !part.length) return nil;
    return name.lastPathComponent;
}

static BOOL IPSWRangeCheckFreeSpace(NSURL *directory, NSString *name, uint64_t bytes, NSError **error) {
    uint64_t reserve = 256ull << 20;
    uint64_t required = bytes > UINT64_MAX - reserve ? UINT64_MAX : bytes + reserve;
    NSDictionary *filesystem = [NSFileManager.defaultManager attributesOfFileSystemForPath:directory.path error:error];
    if (filesystem && [filesystem[NSFileSystemFreeSize] unsignedLongLongValue] >= required) return YES;
    if (error && !*error) *error = IPSWRangeError(34, [NSString stringWithFormat:@"磁盘剩余空间不足，暂存 %@ 约需 %@",
        name, [NSByteCountFormatter stringFromByteCount:(int64_t)MIN(required, (uint64_t)INT64_MAX) countStyle:NSByteCountFormatterCountStyleFile]]);
    return NO;
}

typedef struct {
    size_t length;
    union { CC_SHA1_CTX sha1; CC_SHA256_CTX sha256; CC_SHA512_CTX sha512; } context;
} IPSWMemberDigest;

static BOOL IPSWMemberDigestValid(NSData *expected) {
    if (!expected) return YES;
    switch (expected.length) {
        case CC_SHA1_DIGEST_LENGTH:
        case CC_SHA256_DIGEST_LENGTH:
        case CC_SHA384_DIGEST_LENGTH:
        case CC_SHA512_DIGEST_LENGTH: return YES;
        default: return NO;
    }
}

static BOOL IPSWMemberDigestBegin(IPSWMemberDigest *state, NSData *expected) {
    state->length = expected.length;
    if (!expected) return YES;
    switch (state->length) {
        case CC_SHA1_DIGEST_LENGTH: return CC_SHA1_Init(&state->context.sha1) == 1;
        case CC_SHA256_DIGEST_LENGTH: return CC_SHA256_Init(&state->context.sha256) == 1;
        case CC_SHA384_DIGEST_LENGTH: return CC_SHA384_Init(&state->context.sha512) == 1;
        case CC_SHA512_DIGEST_LENGTH: return CC_SHA512_Init(&state->context.sha512) == 1;
        default: return NO;
    }
}

static void IPSWMemberDigestUpdate(IPSWMemberDigest *state, const uint8_t *bytes, size_t count) {
    switch (state->length) {
        case CC_SHA1_DIGEST_LENGTH: CC_SHA1_Update(&state->context.sha1, bytes, (CC_LONG)count); break;
        case CC_SHA256_DIGEST_LENGTH: CC_SHA256_Update(&state->context.sha256, bytes, (CC_LONG)count); break;
        case CC_SHA384_DIGEST_LENGTH: CC_SHA384_Update(&state->context.sha512, bytes, (CC_LONG)count); break;
        case CC_SHA512_DIGEST_LENGTH: CC_SHA512_Update(&state->context.sha512, bytes, (CC_LONG)count); break;
    }
}

static BOOL IPSWMemberSHA384Begin(IPSWMemberDigest *state) {
    state->length = CC_SHA384_DIGEST_LENGTH;
    return CC_SHA384_Init(&state->context.sha512) == 1;
}

static NSData *IPSWMemberDigestFinalize(IPSWMemberDigest *state) {
    uint8_t actual[CC_SHA512_DIGEST_LENGTH];
    int ok = 0;
    switch (state->length) {
        case 0: return [NSData data];
        case CC_SHA1_DIGEST_LENGTH: ok = CC_SHA1_Final(actual, &state->context.sha1); break;
        case CC_SHA256_DIGEST_LENGTH: ok = CC_SHA256_Final(actual, &state->context.sha256); break;
        case CC_SHA384_DIGEST_LENGTH: ok = CC_SHA384_Final(actual, &state->context.sha512); break;
        case CC_SHA512_DIGEST_LENGTH: ok = CC_SHA512_Final(actual, &state->context.sha512); break;
    }
    return ok == 1 ? [NSData dataWithBytes:actual length:state->length] : nil;
}

static BOOL IPSWMemberDigestMatches(IPSWMemberDigest *state, NSData *expected) {
    if (!expected) return state->length == 0;
    NSData *actual = IPSWMemberDigestFinalize(state);
    return actual.length == expected.length &&
        memcmp(actual.bytes, expected.bytes, state->length) == 0;
}

static BOOL IPSWRangeSameFileState(const struct stat *before, const struct stat *after) {
    return before->st_dev == after->st_dev && before->st_ino == after->st_ino && before->st_size == after->st_size &&
        before->st_mtimespec.tv_sec == after->st_mtimespec.tv_sec && before->st_mtimespec.tv_nsec == after->st_mtimespec.tv_nsec &&
        before->st_ctimespec.tv_sec == after->st_ctimespec.tv_sec && before->st_ctimespec.tv_nsec == after->st_ctimespec.tv_nsec;
}

static BOOL IPSWRangeWriteAt(int descriptor, const uint8_t *bytes, size_t length, uint64_t offset);

// For a local IPSW, read the exact ZIP member range directly. For a downloaded
// deflate member the resume file contains only that member (offset is zero).
// Never publish the output until every output byte has passed CRC, the
// applicable BuildManifest Digest, and the staging file is durable.
static BOOL IPSWRangeStageMember(NSURL *source, uint64_t offset, NSURL *outputURL, NSDictionary *member,
    NSData *expectedDigest, BOOL (^canceled)(void), void (^progress)(uint64_t, uint64_t), NSError **error) {
    uint64_t compressed = [member[@"compressed"] unsignedLongLongValue];
    uint64_t expectedSize = [member[@"size"] unsignedLongLongValue];
    int method = [member[@"method"] intValue];
    BOOL stored = method == 0;
    if (!IPSWMemberDigestValid(expectedDigest)) {
        if (error) *error = IPSWRangeError(44, @"Apple BuildManifest component Digest is malformed");
        return NO;
    }
    NSData *verifiedDigest = IPSWRangeMemberPathUsesAEA(member[@"name"]) ? nil : expectedDigest;
    IPSWMemberDigest digest;
    if (!IPSWMemberDigestBegin(&digest, verifiedDigest)) {
        if (error) *error = IPSWRangeError(44, @"Apple BuildManifest component Digest is malformed");
        return NO;
    }
    if ((!stored && method != 8) || !compressed || !expectedSize || compressed > IPSWMemberMaximumSize ||
        expectedSize > IPSWMemberMaximumSize || offset > (uint64_t)INT64_MAX - compressed || (stored && compressed != expectedSize)) {
        if (error) *error = IPSWRangeError(39, @"IPSW component exceeds its staging bounds");
        return NO;
    }
    int input = open(source.fileSystemRepresentation, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    struct stat before;
    if (input < 0 || fstat(input, &before) != 0 || !S_ISREG(before.st_mode) || before.st_size < 0 ||
        offset + compressed > (uint64_t)before.st_size) {
        if (input >= 0) close(input);
        if (error) *error = IPSWRangeError(26, @"IPSW component source is missing or truncated");
        return NO;
    }
    NSURL *temporary = [[outputURL URLByDeletingLastPathComponent] URLByAppendingPathComponent:
        [@".member-" stringByAppendingString:NSUUID.UUID.UUIDString]];
    int output = open(temporary.fileSystemRepresentation, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    if (output < 0) {
        close(input);
        if (error) *error = IPSWRangeError(23, @"Could not create component staging file");
        return NO;
    }
    const size_t chunkSize = 1u << 20;
    uint8_t *in = malloc(chunkSize), *out = stored ? NULL : malloc(chunkSize);
    NSError *failure = in && (stored || out) ? nil : IPSWRangeError(24, @"Not enough memory to stage a component");
    z_stream stream = {0};
    BOOL initialized = !failure && !stored && inflateInit2(&stream, -MAX_WBITS) == Z_OK;
    if (!failure && !stored && !initialized) failure = IPSWRangeError(28, @"Could not initialize ZIP deflate decoder");
    uint64_t readBytes = 0, written = 0;
    uint32_t crc = crc32(0L, Z_NULL, 0);
    BOOL ended = NO;
    while (!failure && !ended) {
        if (canceled && canceled()) { failure = IPSWRangeError(25, @"IPSW component acquisition cancelled"); break; }
        size_t produced = 0;
        if (!stream.avail_in && readBytes < compressed) {
            ssize_t n = pread(input, in, (size_t)MIN((uint64_t)chunkSize, compressed - readBytes), (off_t)(offset + readBytes));
            if (n < 0 && errno == EINTR) continue;
            if (n <= 0) { failure = IPSWRangeError(26, @"IPSW component source changed or ended early"); break; }
            readBytes += (uint64_t)n;
            if (stored) { produced = (size_t)n; ended = readBytes == compressed; }
            else { stream.next_in = in; stream.avail_in = (uInt)n; }
        }
        if (!stored) {
            uInt available = stream.avail_in;
            stream.next_out = out;
            stream.avail_out = (uInt)chunkSize;
            int status = inflate(&stream, Z_NO_FLUSH);
            produced = chunkSize - stream.avail_out;
            ended = status == Z_STREAM_END;
            if ((!ended && (status != Z_OK || (!produced && stream.avail_in == available))) ||
                (ended && (stream.avail_in || readBytes != compressed))) {
                failure = IPSWRangeError(29, @"IPSW deflate stream is truncated, corrupt, or has trailing data"); break;
            }
        }
        const uint8_t *bytes = stored ? in : out;
        if (produced > expectedSize - written) { failure = IPSWRangeError(30, @"IPSW component exceeds its declared size"); break; }
        if (produced && !IPSWRangeWriteAt(output, bytes, produced, written)) {
            failure = IPSWRangeError(27, @"Component staging write failed"); break;
        }
        if (produced) {
            crc = crc32(crc, bytes, (uInt)produced);
            IPSWMemberDigestUpdate(&digest, bytes, produced);
            written += produced;
        }
        if (progress) progress(readBytes, compressed);
    }
    if (initialized) inflateEnd(&stream);
    free(in); free(out);
    struct stat after;
    if (!failure && (fstat(input, &after) != 0 || !IPSWRangeSameFileState(&before, &after)))
        failure = IPSWRangeError(26, @"IPSW component source changed during staging");
    close(input);
    if (!failure && (written != expectedSize || crc != [member[@"crc"] unsignedIntValue]))
        failure = IPSWRangeError(30, @"IPSW component size or CRC32 mismatch");
    if (!failure && !IPSWMemberDigestMatches(&digest, verifiedDigest))
        failure = IPSWRangeError(35, @"IPSW component failed Apple BuildManifest Digest validation");
    if (!failure && fsync(output) != 0) failure = IPSWRangeError(33, @"Flushing IPSW staging file failed");
    if (close(output) != 0 && !failure) failure = IPSWRangeError(33, @"Closing IPSW staging file failed");
    if (!failure && canceled && canceled()) failure = IPSWRangeError(25, @"IPSW component acquisition cancelled");
    if (!failure && [NSFileManager.defaultManager moveItemAtURL:temporary toURL:outputURL error:&failure]) return YES;
    [NSFileManager.defaultManager removeItemAtURL:temporary error:nil];
    if (error) *error = failure ?: IPSWRangeError(36, @"IPSW component could not be committed");
    return NO;
}

static BOOL IPSWRangeVerifyPlainFile(NSURL *fileURL, NSDictionary *member, BOOL (^canceled)(void),
    void (^progress)(uint64_t, uint64_t), NSError **error) {
    if (error) *error = nil;
    uint64_t size = [member[@"size"] unsignedLongLongValue];
    if (!size || size > IPSWMemberMaximumSize) {
        if (error) *error = IPSWRangeError(39, @"IPSW component exceeds its verification bounds");
        return NO;
    }
    if (canceled && canceled()) {
        if (error) *error = IPSWRangeError(25, @"IPSW component verification cancelled");
        return NO;
    }
    int fd = open(fileURL.fileSystemRepresentation, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) {
        if (error) *error = IPSWRangeError(26, @"IPSW component is missing or cannot be opened");
        return NO;
    }
    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode)) {
        close(fd);
        if (error) *error = IPSWRangeError(26, @"IPSW component cannot be inspected");
        return NO;
    }
    if ((uint64_t)st.st_size != size) {
        close(fd);
        if (error) *error = IPSWRangeError(30, @"IPSW component size does not match the ZIP directory");
        return NO;
    }
    uint8_t *buffer = malloc(1 << 20);
    if (!buffer) {
        close(fd);
        if (error) *error = IPSWRangeError(24, @"Not enough memory to verify an IPSW component");
        return NO;
    }
    uint32_t crc = crc32(0L, Z_NULL, 0); uint64_t done = 0;
    while (done < size && !(canceled && canceled())) {
        ssize_t count = read(fd, buffer, (size_t)MIN(size - done, (1ull << 20)));
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) {
            free(buffer); close(fd);
            if (error) *error = IPSWRangeError(26, @"IPSW component ended early or could not be read");
            return NO;
        }
        crc = crc32(crc, buffer, (uInt)count); done += (uint64_t)count;
        if (progress) progress(done, size);
    }
    struct stat after;
    BOOL unchanged = fstat(fd, &after) == 0 && IPSWRangeSameFileState(&st, &after);
    free(buffer);
    close(fd);
    if (canceled && canceled()) {
        if (error) *error = IPSWRangeError(25, @"IPSW component verification cancelled");
        return NO;
    }
    if (!unchanged) {
        if (error) *error = IPSWRangeError(26, @"IPSW component changed during verification");
        return NO;
    }
    if (done != size || crc != [member[@"crc"] unsignedIntValue]) {
        if (error) *error = IPSWRangeError(30, @"IPSW component size or ZIP CRC32 does not match the ZIP directory");
        return NO;
    }
    return YES;
}

static BOOL IPSWRangeReceiptEntryHasCRC(id entry) {
    if (![entry isKindOfClass:NSDictionary.class]) return NO;
    id file = entry[@"file"], size = entry[@"bytes"], crc = entry[@"zipCRC32"];
    return [file isKindOfClass:NSString.class] && [file isEqual:IPSWRangeSafeFileName(file)] &&
        [size isKindOfClass:NSNumber.class] && [size unsignedLongLongValue] > 0 &&
        [size unsignedLongLongValue] <= IPSWMemberMaximumSize && [size isEqual:@([size unsignedLongLongValue])] &&
        [crc isKindOfClass:NSNumber.class] && [crc isEqual:@([crc unsignedIntValue])];
}

static BOOL IPSWRangeInstallManifestCopy(NSURL *source, NSURL *folder, NSData *data, NSError **error) {
    NSURL *extracted = [folder URLByAppendingPathComponent:@"extracted" isDirectory:YES];
    if (![NSFileManager.defaultManager createDirectoryAtURL:extracted withIntermediateDirectories:YES attributes:nil error:error]) return NO;
    NSURL *target = [extracted URLByAppendingPathComponent:@"BuildManifest.plist"];
    NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:target.path error:nil];
    if (attributes && ![attributes[NSFileType] isEqual:NSFileTypeRegular]) {
        if (error) *error = IPSWRangeError(49, @"extracted/BuildManifest.plist 不是普通文件，已拒绝覆盖"); return NO;
    }
    NSData *existing = [attributes[NSFileSize] unsignedLongLongValue] == data.length
        ? [NSData dataWithContentsOfURL:target] : nil;
    if ([existing isEqualToData:data]) return YES;
    if (attributes && ![NSFileManager.defaultManager removeItemAtURL:target error:error]) return NO;
    return [NSFileManager.defaultManager copyItemAtURL:source toURL:target error:error];
}

static NSData *IPSWRangeDigestData(id value) {
    if ([value isKindOfClass:NSData.class]) return value;
    if (![value isKindOfClass:NSString.class] || ![value length]) return nil;
    NSString *text = value;
    NSCharacterSet *hex = [NSCharacterSet characterSetWithCharactersInString:@"0123456789abcdefABCDEF"];
    if (text.length % 2 == 0 && [text rangeOfCharacterFromSet:hex.invertedSet].location == NSNotFound) {
        NSMutableData *result = [NSMutableData dataWithLength:text.length / 2];
        uint8_t *bytes = result.mutableBytes;
        for (NSUInteger i = 0; i < result.length; i++) {
            unsigned value = 0;
            if (![[NSScanner scannerWithString:[text substringWithRange:NSMakeRange(i * 2, 2)]] scanHexInt:&value]) return nil;
            bytes[i] = (uint8_t)value;
        }
        return result;
    }
    return [[NSData alloc] initWithBase64EncodedString:text options:0];
}

static NSDictionary *IPSWRangeSelectIdentity(NSDictionary *build, NSDictionary *record, NSError **error);
static NSDictionary *IPSWRangeAEAMetadata(NSURL *fileURL, NSError **error);

// Run on a worker. Compare ZIP CRC and, for non-AEA members, the manifest
// digest in one pass. AEA1's manifest Digest is not the SHA-384 of its raw
// encrypted container; iDroid likewise leaves AEA integrity to its decoder's
// segment HMAC and SHA-256 checks. Neither check is signing authorization.
// When actualSHA384 is requested, also hash the exact bytes transferred over
// vsock in that same pass; this is transport integrity, not Apple signing.
static BOOL IPSWRangeVerifyReceiptComponent(NSURL *url, NSDictionary *entry, NSData *expected,
    BOOL (^canceled)(void), void (^progress)(uint64_t, uint64_t),
    NSData **actualSHA384, NSError **error) {
    if (error) *error = nil;
    if (actualSHA384) *actualSHA384 = nil;
    if (!IPSWRangeReceiptEntryHasCRC(entry)) {
        if (error) *error = IPSWRangeError(39, @"IPSW component receipt has invalid size or ZIP CRC metadata");
        return NO;
    }
    if (!IPSWMemberDigestValid(expected)) {
        if (error) *error = IPSWRangeError(44, @"Apple BuildManifest component Digest is malformed");
        return NO;
    }
    NSData *verifiedDigest = IPSWRangeEntryUsesAEA(entry) ? nil : expected;
    IPSWMemberDigest digest;
    if (!IPSWMemberDigestBegin(&digest, verifiedDigest)) {
        if (error) *error = IPSWRangeError(44, @"Apple BuildManifest component Digest is malformed");
        return NO;
    }
    IPSWMemberDigest transferDigest = {0};
    const BOOL captureTransferDigest = actualSHA384 != nil;
    if (captureTransferDigest && !IPSWMemberSHA384Begin(&transferDigest)) {
        if (error) *error = IPSWRangeError(44, @"Apple raw transfer SHA-384 could not be initialized");
        return NO;
    }
    uint64_t size = [entry[@"bytes"] unsignedLongLongValue];
    int fd = open(url.fileSystemRepresentation, O_RDONLY | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0) {
        if (error) *error = IPSWRangeError(26, @"IPSW component is missing or cannot be opened");
        return NO;
    }
    struct stat before;
    if (fstat(fd, &before) != 0 || !S_ISREG(before.st_mode) || before.st_size <= 0) {
        close(fd);
        if (error) *error = IPSWRangeError(26, @"IPSW component cannot be inspected");
        return NO;
    }
    if ((uint64_t)before.st_size != size) {
        close(fd);
        if (error) *error = IPSWRangeError(30, @"IPSW component size does not match the ZIP directory");
        return NO;
    }
    const size_t chunkSize = 1u << 20;
    uint8_t *buffer = malloc(chunkSize);
    if (!buffer) {
        close(fd);
        if (error) *error = IPSWRangeError(24, @"Not enough memory to verify an IPSW component");
        return NO;
    }
    uint64_t total = 0;
    uint32_t crc = crc32(0L, Z_NULL, 0);
    while (total < size) {
        if (canceled && canceled()) {
            free(buffer); close(fd);
            if (error) *error = IPSWRangeError(25, @"IPSW component verification cancelled");
            return NO;
        }
        size_t requested = (size_t)MIN(size - total, chunkSize);
        ssize_t count = read(fd, buffer, requested);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) {
            free(buffer); close(fd);
            if (error) *error = IPSWRangeError(26, @"IPSW component ended early or could not be read");
            return NO;
        }
        crc = crc32(crc, buffer, (uInt)count);
        IPSWMemberDigestUpdate(&digest, buffer, (size_t)count);
        if (captureTransferDigest)
            IPSWMemberDigestUpdate(&transferDigest, buffer, (size_t)count);
        total += (uint64_t)count;
        if (progress) progress(total, size);
    }
    struct stat after;
    BOOL unchanged = fstat(fd, &after) == 0 && IPSWRangeSameFileState(&before, &after);
    free(buffer);
    close(fd);
    if (canceled && canceled()) {
        if (error) *error = IPSWRangeError(25, @"IPSW component verification cancelled");
        return NO;
    }
    if (!unchanged) {
        if (error) *error = IPSWRangeError(26, @"IPSW component changed during verification");
        return NO;
    }
    if (total != size || crc != [entry[@"zipCRC32"] unsignedIntValue]) {
        if (error) *error = IPSWRangeError(30, @"IPSW component size or ZIP CRC32 does not match the ZIP directory");
        return NO;
    }
    if (!IPSWMemberDigestMatches(&digest, verifiedDigest)) {
        if (error) *error = IPSWRangeError(35, @"IPSW component failed Apple BuildManifest Digest validation");
        return NO;
    }
    if (captureTransferDigest) {
        NSData *result = IPSWMemberDigestFinalize(&transferDigest);
        if (result.length != CC_SHA384_DIGEST_LENGTH) {
            if (error) *error = IPSWRangeError(44, @"Apple raw transfer SHA-384 could not be finalized");
            return NO;
        }
        *actualSHA384 = result;
    }
    return YES;
}

static BOOL IPSWRangeVerifyZIPMember(NSURL *fileURL, NSDictionary *member, NSData *expectedDigest,
    BOOL (^canceled)(void), NSError **error) {
    if (!expectedDigest || IPSWRangeMemberPathUsesAEA(member[@"name"]))
        return IPSWRangeVerifyPlainFile(fileURL, member, canceled, nil, error);
    NSDictionary *entry = @{ @"file":IPSWRangeSafeFileName(member[@"name"]) ?: @"",
        @"bytes":member[@"size"] ?: @0, @"zipCRC32":member[@"crc"] ?: @0 };
    return IPSWRangeVerifyReceiptComponent(fileURL, entry, expectedDigest, canceled, nil, NULL, error);
}

static BOOL IPSWRangeVerifyReceiptPayload(NSURL *folder, NSDictionary *record, NSDictionary *receipt,
    BOOL (^canceled)(void),
    void (^progress)(NSString *, uint64_t, uint64_t)) {
    id components = receipt[@"components"];
    if (![receipt[@"stagingRevision"] isEqual:@(IPSWRangeStagingRevision)] ||
        ![receipt[@"bootable"] isEqual:@NO] || ![receipt[@"appleBootAuthorizationVerified"] isEqual:@NO] ||
        ![components isKindOfClass:NSDictionary.class] || ![components count]) return NO;
    NSURL *directory = [folder URLByAppendingPathComponent:@"components" isDirectory:YES];
    NSURL *manifestURL = [directory URLByAppendingPathComponent:@"BuildManifest.plist"];
    NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:manifestURL.path error:nil];
    unsigned long long manifestBytes = [attributes[NSFileSize] unsignedLongLongValue];
    NSData *manifestData = [attributes[NSFileType] isEqual:NSFileTypeRegular] && manifestBytes > 0 &&
        manifestBytes <= IPSWManifestMaximumSize ? [NSData dataWithContentsOfURL:manifestURL] : nil;
    NSString *manifestSHA256 = manifestData ? IPSWRangeSHA256(manifestData.bytes, manifestData.length) : nil;
    if (!manifestSHA256 || ![manifestSHA256 isEqual:receipt[@"manifestSHA256"]]) return NO;
    NSString *pinnedManifestHash = [record[@"buildManifestSHA256"] isKindOfClass:NSString.class]
        ? record[@"buildManifestSHA256"] : nil;
    if (pinnedManifestHash.length &&
        ![[manifestSHA256 lowercaseString] isEqualToString:[pinnedManifestHash lowercaseString]]) return NO;
    id buildValue = [NSPropertyListSerialization propertyListWithData:manifestData options:NSPropertyListImmutable format:nil error:nil];
    if (![buildValue isKindOfClass:NSDictionary.class]) return NO;
    NSDictionary *build = buildValue;
    if (![build[@"ProductBuildVersion"] isEqual:record[@"build"]] || ![build[@"ProductVersion"] isEqual:record[@"version"]] ||
        ![receipt[@"product"] isEqual:record[@"device"]] || ![receipt[@"board"] isEqual:record[@"board"]] ||
        ![receipt[@"build"] isEqual:record[@"build"]] || ![receipt[@"version"] isEqual:record[@"version"]]) return NO;
    NSDictionary *identity = IPSWRangeSelectIdentity(build, record, nil);
    if (!identity || ![receipt[@"identity"] isEqual:(identity[@"Info"] ?: @{})]) return NO;
    NSDictionary *manifest = identity[@"Manifest"];
    NSArray *expectedNames = IPSWComponentsForComponentPlan(
        record, IPSWRequiredComponents(record), manifest);
    if (!expectedNames.count || expectedNames.count != [components count]) return NO;
    NSSet *expectedSet = [NSSet setWithArray:expectedNames];
    if (![expectedSet isEqual:[NSSet setWithArray:[components allKeys]]]) return NO;
    NSURL *extractedManifest = [[folder URLByAppendingPathComponent:@"extracted" isDirectory:YES]
        URLByAppendingPathComponent:@"BuildManifest.plist"];
    NSDictionary *extractedAttributes = [NSFileManager.defaultManager attributesOfItemAtPath:extractedManifest.path error:nil];
    NSData *extractedBytes = [extractedAttributes[NSFileType] isEqual:NSFileTypeRegular] &&
        [extractedAttributes[NSFileSize] unsignedLongLongValue] == manifestData.length
        ? [NSData dataWithContentsOfURL:extractedManifest] : nil;
    if (![extractedBytes isEqualToData:manifestData]) return NO;
    NSMutableSet *expectedPersonalization = [NSMutableSet set];
    for (NSString *component in expectedNames) {
        NSDictionary *item = manifest[component];
        NSDictionary *info = [item[@"Info"] isKindOfClass:NSDictionary.class] ? item[@"Info"] : nil;
        NSString *memberName = [info[@"Path"] isKindOfClass:NSString.class] ? info[@"Path"] : nil;
        NSString *fileName = IPSWRangeSafeFileName(memberName);
        if (!memberName.length || !fileName) return NO;
        NSDictionary *entry = components[component];
        if (![entry isKindOfClass:NSDictionary.class] || ![entry[@"member"] isEqual:memberName] ||
            ![entry[@"file"] isEqual:fileName] ||
            ![entry[@"personalize"] isEqual:@([info[@"Personalize"] respondsToSelector:@selector(boolValue)] && [info[@"Personalize"] boolValue])]) return NO;
        BOOL requiresImage4 = NO;
        for (id value in [info[@"RestoreRequestRules"] isKindOfClass:NSArray.class] ? info[@"RestoreRequestRules"] : @[]) {
            NSDictionary *rule = [value isKindOfClass:NSDictionary.class] ? value : nil;
            NSDictionary *conditions = [rule[@"Conditions"] isKindOfClass:NSDictionary.class] ? rule[@"Conditions"] : @{};
            if ([conditions[@"ApRequiresImage4"] isEqual:@YES]) { requiresImage4 = YES; break; }
        }
        if (![entry[@"requiresImage4"] isEqual:@(requiresImage4)]) return NO;
        id digestValue = item[@"Digest"];
        NSData *digest = IPSWRangeDigestData(digestValue);
        if (digestValue && !digest) return NO;
        NSString *manifestDigest = [digestValue isKindOfClass:NSData.class] ? [digestValue base64EncodedStringWithOptions:0] :
            [digestValue isKindOfClass:NSString.class] ? digestValue : @"";
        if (![entry[@"manifestDigest"] isEqual:manifestDigest]) return NO;
        NSURL *componentURL = [directory URLByAppendingPathComponent:fileName];
        if (!IPSWRangeVerifyReceiptComponent(componentURL, entry, digest, canceled,
            ^(uint64_t done, uint64_t total) { if (progress) progress(component, done, total); }, NULL, NULL)) return NO;
        if ([info[@"Personalize"] respondsToSelector:@selector(boolValue)] && [info[@"Personalize"] boolValue])
            [expectedPersonalization addObject:component];
        BOOL expectsAEA = [entry[@"container"] isEqual:@"AEA1"];
        if (![entry[@"needsAEAKey"] isEqual:@(expectsAEA)] ||
            ![entry[@"container"] isEqual:(expectsAEA ? @"AEA1" : @"plain")]) return NO;
        NSFileHandle *componentHead = [NSFileHandle fileHandleForReadingAtPath:componentURL.path];
        NSData *magic = [componentHead readDataOfLength:4]; [componentHead closeFile];
        BOOL actualAEA = magic.length == 4 && memcmp(magic.bytes, "AEA1", 4) == 0;
        if (actualAEA != expectsAEA) return NO;
        if (expectsAEA) {
            NSError *metadataError = nil; NSDictionary *aea = IPSWRangeAEAMetadata(componentURL, &metadataError);
            NSString *sidecarName = [fileName stringByAppendingString:@".aea-metadata.json"];
            NSURL *sidecarURL = [directory URLByAppendingPathComponent:sidecarName];
            NSDictionary *sidecarAttributes = [NSFileManager.defaultManager attributesOfItemAtPath:sidecarURL.path error:nil];
            unsigned long long sidecarSize = [sidecarAttributes[NSFileSize] unsignedLongLongValue];
            NSData *sidecarData = [sidecarAttributes[NSFileType] isEqual:NSFileTypeRegular] && sidecarSize > 0 &&
                sidecarSize <= (32ull << 20) ? [NSData dataWithContentsOfURL:sidecarURL] : nil;
            id sidecar = sidecarData ? [NSJSONSerialization JSONObjectWithData:sidecarData options:0 error:nil] : nil;
            if (!aea || ![aea isEqual:entry[@"aeaMetadata"]] || ![sidecar isEqual:aea] ||
                ![entry[@"aeaMetadataFile"] isEqual:sidecarName]) return NO;
        }
    }
    id personalization = receipt[@"personalizationRequiredComponents"];
    if (![personalization isKindOfClass:NSArray.class]) return NO;
    for (id value in personalization) if (![value isKindOfClass:NSString.class]) return NO;
    if (![expectedPersonalization isEqual:[NSSet setWithArray:personalization]]) return NO;
    BOOL needsAEA = NO;
    for (NSDictionary *entry in [components allValues]) needsAEA |= [entry[@"needsAEAKey"] boolValue];
    if (![receipt[@"requiresAEAKeyService"] isEqual:@(needsAEA)]) return NO;
    return !(canceled && canceled());
}

// AEA1 keeps a bounded key/value metadata table immediately after its 12-byte
// prologue. Capture that table without attempting decryption. The values are
// needed by the later WKMS/HPKE step (notably fcs-key-url and fcs-response),
// while the encrypted payload remains untouched until a verified key is given.
static NSDictionary *IPSWRangeAEAMetadata(NSURL *fileURL, NSError **error) {
    NSFileHandle *handle = [NSFileHandle fileHandleForReadingAtPath:fileURL.path];
    NSData *header = [handle readDataOfLength:12];
    if (!header || header.length < 12 || memcmp(header.bytes, "AEA1", 4) != 0) {
        [handle closeFile];
        if (error) *error = IPSWRangeError(46, @"AEA1 header is truncated or invalid");
        return nil;
    }
    const uint8_t *bytes = header.bytes;
    uint32_t authLength = IPSWRangeU32(bytes + 8);
    if (!authLength || authLength > (16u << 20)) {
        [handle closeFile];
        if (error) *error = IPSWRangeError(46, @"AEA metadata length exceeds the safety bound");
        return nil;
    }
    NSData *auth = [handle readDataOfLength:authLength];
    [handle closeFile];
    if (auth.length != authLength) {
        if (error) *error = IPSWRangeError(46, @"AEA metadata is truncated");
        return nil;
    }
    NSMutableDictionary *result = [NSMutableDictionary dictionary];
    NSUInteger at = 0;
    while (at < auth.length) {
        if (auth.length - at < 4) {
            if (error) *error = IPSWRangeError(46, @"AEA metadata entry length is truncated");
            return nil;
        }
        uint32_t entryLength = IPSWRangeU32((const uint8_t *)auth.bytes + at);
        if (entryLength < 5 || entryLength - 4 > auth.length - at - 4) {
            if (error) *error = IPSWRangeError(46, @"AEA metadata entry length is invalid");
            return nil;
        }
        NSData *entry = [auth subdataWithRange:NSMakeRange(at + 4, entryLength - 4)];
        const uint8_t *entryBytes = entry.bytes; const void *separator = memchr(entryBytes, 0, entry.length);
        if (!separator) {
            if (error) *error = IPSWRangeError(46, @"AEA metadata entry has no key separator");
            return nil;
        }
        NSUInteger keyLength = (const uint8_t *)separator - entryBytes;
        NSString *key = [[NSString alloc] initWithBytes:entryBytes length:keyLength encoding:NSUTF8StringEncoding];
        if (!key.length || [key rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) {
            if (error) *error = IPSWRangeError(46, @"AEA metadata key is invalid");
            return nil;
        }
        NSData *value = [entry subdataWithRange:NSMakeRange(keyLength + 1, entry.length - keyLength - 1)];
        NSString *text = [[NSString alloc] initWithData:value encoding:NSUTF8StringEncoding];
        result[key] = text ?: [value base64EncodedStringWithOptions:0];
        at += 4 + entryLength - 4;
    }
    return result.copy;
}

@interface IPSWRangeWorkQueue : NSObject
@property(nonatomic, strong) NSLock *lock;
@property(nonatomic, copy) NSArray<NSNumber *> *pending;
@property(nonatomic) NSUInteger cursor;
@property(nonatomic) uint64_t completed;
@property(nonatomic, strong) NSMutableDictionary<NSString *, NSString *> *hashes;
@property(nonatomic, strong) NSError *failure;
- (NSNumber *)takeNext;
@end
@implementation IPSWRangeWorkQueue
- (instancetype)init { if ((self = [super init])) { _lock = [NSLock new]; _hashes = [NSMutableDictionary dictionary]; } return self; }
- (NSNumber *)takeNext { [self.lock lock]; NSNumber *value = self.cursor < self.pending.count ? self.pending[self.cursor++] : nil; [self.lock unlock]; return value; }
@end

static NSString *IPSWRangeSHA256(const void *bytes, size_t length) {
    uint8_t digest[CC_SHA256_DIGEST_LENGTH]; CC_SHA256(bytes, (CC_LONG)length, digest); NSMutableString *text = [NSMutableString stringWithCapacity:64];
    for (unsigned i = 0; i < sizeof(digest); i++) [text appendFormat:@"%02x", digest[i]]; return text;
}

static BOOL IPSWRangeWriteAt(int descriptor, const uint8_t *bytes, size_t length, uint64_t offset) {
    size_t written = 0;
    while (written < length) { ssize_t count = pwrite(descriptor, bytes + written, length - written, (off_t)(offset + written));
        if (count < 0 && errno == EINTR) continue; if (count <= 0) return NO; written += (size_t)count; }
    return YES;
}

static NSString *IPSWRangeHashAt(int descriptor, size_t length, uint64_t offset) {
    uint8_t *buffer = malloc(length ?: 1); if (!buffer) return nil; size_t readCount = 0;
    while (readCount < length) { ssize_t count = pread(descriptor, buffer + readCount, length - readCount, (off_t)(offset + readCount));
        if (count < 0 && errno == EINTR) continue; if (count <= 0) { free(buffer); return nil; } readCount += (size_t)count; }
    NSString *result = IPSWRangeSHA256(buffer, length); free(buffer); return result;
}

static NSURL *IPSWRangeFetchMember(NSURL *url, NSDictionary *archive, NSURL *directory, NSDictionary *member,
    NSData *expectedDigest, BOOL (^canceled)(void),
    void (^progress)(uint64_t done, uint64_t total), NSError **error) {
    NSString *name = member[@"name"], *fileName = IPSWRangeSafeFileName(name);
    if (!fileName) { if (error) *error = IPSWRangeError(31, @"Unsafe IPSW member filename"); return nil; }
    uint64_t archiveSize = [archive[@"total"] unsignedLongLongValue];
    NSString *etag = archive[@"etag"];
    NSURL *finalURL = [directory URLByAppendingPathComponent:fileName];
    if ([NSFileManager.defaultManager fileExistsAtPath:finalURL.path]) {
        // CRC and SHA share a single read; most of a restore is large stored
        // members. A bad cache is acquired again once, never marked complete.
        NSError *verificationError = nil;
        if (IPSWRangeVerifyZIPMember(finalURL, member, expectedDigest, canceled, &verificationError)) {
            uint64_t size = [member[@"compressed"] unsignedLongLongValue];
            if (progress) progress(size, size);
            return finalURL;
        }
        if (canceled && canceled()) {
            if (error) *error = IPSWRangeError(25, @"IPSW component acquisition cancelled");
            return nil;
        }
        if (!IPSWRangeShouldDiscardResume(verificationError)) {
            if (error) *error = verificationError ?: IPSWRangeError(36, @"IPSW cached component verification failed");
            return nil;
        }
        if (![NSFileManager.defaultManager removeItemAtURL:finalURL error:error]) return nil;
    }
    NSURL *cache = [directory URLByAppendingPathComponent:@".range-cache" isDirectory:YES]; if (![NSFileManager.defaultManager createDirectoryAtURL:cache withIntermediateDirectories:YES attributes:nil error:error]) return nil;
    NSData *hashData = [name dataUsingEncoding:NSUTF8StringEncoding]; uint8_t digest[CC_SHA256_DIGEST_LENGTH]; CC_SHA256(hashData.bytes, (CC_LONG)hashData.length, digest); NSMutableString *hex = [NSMutableString string]; for (unsigned i = 0; i < sizeof(digest); i++) [hex appendFormat:@"%02x", digest[i]];
    NSURL *partURL = [cache URLByAppendingPathComponent:[hex stringByAppendingString:@".zip-part"]]; NSURL *marksURL = [cache URLByAppendingPathComponent:[hex stringByAppendingString:@".resume.json"]];
    uint64_t compressed = [member[@"compressed"] unsignedLongLongValue], dataOffset = [member[@"data"] unsignedLongLongValue]; const uint64_t chunkSize = IPSW_RANGE_MEMBER_CHUNK_SIZE;
    if (compressed > (64ull << 30) || [member[@"size"] unsignedLongLongValue] > (64ull << 30)) {
        if (error) *error = IPSWRangeError(39, @"IPSW component exceeds the 64 GiB safety bound"); return nil;
    }
    if (!compressed || ![member[@"size"] unsignedLongLongValue]) { if (error) *error = IPSWRangeError(38, @"Required IPSW component is empty"); return nil; }
    NSUInteger chunkCount = (NSUInteger)((compressed + chunkSize - 1) / chunkSize);
    id oldObject = [NSJSONSerialization JSONObjectWithData:[NSData dataWithContentsOfURL:marksURL] ?: [NSData data] options:0 error:nil];
    NSDictionary *old = [oldObject isKindOfClass:NSDictionary.class] ? oldObject : @{};
    NSDictionary *oldChunks = [old[@"chunks"] isKindOfClass:NSDictionary.class] ? old[@"chunks"] : @{};
    BOOL sameArchive = [old[@"etag"] isEqual:etag ?: @""] && [old[@"member"] isEqual:name] &&
        [old[@"archiveSize"] unsignedLongLongValue] == archiveSize && [old[@"dataOffset"] unsignedLongLongValue] == dataOffset &&
        [old[@"compressedSize"] unsignedLongLongValue] == compressed && [old[@"crc"] unsignedIntValue] == [member[@"crc"] unsignedIntValue];
    int descriptor = open(partURL.fileSystemRepresentation, O_CREAT | O_RDWR | O_NOFOLLOW, 0600);
    if (descriptor < 0) { if (error) *error = IPSWRangeError(32, @"Cannot open IPSW component resume file"); return nil; }
    NSMutableDictionary *verifiedChunks = [NSMutableDictionary dictionary]; NSMutableArray<NSNumber *> *pendingChunks = [NSMutableArray array]; uint64_t completed = 0;
    for (NSUInteger i = 0; i < chunkCount; i++) {
        uint64_t offset = (uint64_t)i * chunkSize; size_t length = (size_t)MIN(chunkSize, compressed - offset); NSString *key = [NSString stringWithFormat:@"%lu", (unsigned long)i];
        NSString *expectedHash = sameArchive && [oldChunks[key] isKindOfClass:NSString.class] ? oldChunks[key] : nil;
        NSString *actualHash = expectedHash ? IPSWRangeHashAt(descriptor, length, offset) : nil;
        if (expectedHash.length && [expectedHash isEqual:actualHash]) { verifiedChunks[key] = expectedHash; completed += length; }
        else [pendingChunks addObject:@(i)];
    }
    uint64_t plainSize = [member[@"size"] unsignedLongLongValue]; uint64_t outputExtra = [member[@"method"] intValue] == 0 ? 0 : plainSize;
    // Both member sizes are bounded to 64 GiB, so this sum cannot overflow.
    if (!IPSWRangeCheckFreeSpace(directory, fileName, compressed - completed + outputExtra, error)) {
        close(descriptor);
        return nil;
    }
    if (ftruncate(descriptor, (off_t)compressed) != 0) {
        close(descriptor); if (error) *error = IPSWRangeError(32, @"Cannot allocate IPSW component resume file"); return nil;
    }
    IPSWRangeWorkQueue *work = [IPSWRangeWorkQueue new]; work.pending = pendingChunks; work.hashes = verifiedChunks; work.completed = completed;
    NSOperationQueue *workers = [NSOperationQueue new]; workers.maxConcurrentOperationCount = 2;
    for (NSUInteger worker = 0; worker < MIN((NSUInteger)2, pendingChunks.count); worker++) {
        [workers addOperationWithBlock:^{
            for (;;) {
                NSNumber *next = [work takeNext]; if (!next) break;
                [work.lock lock]; BOOL stoppedByFailure = work.failure != nil; [work.lock unlock]; if (stoppedByFailure || (canceled && canceled())) break;
                NSUInteger index = next.unsignedIntegerValue; uint64_t offset = (uint64_t)index * chunkSize; NSUInteger length = (NSUInteger)MIN(chunkSize, compressed - offset); NSData *data = nil; NSError *rangeError = nil;
                for (NSUInteger attempt = 0; attempt < 5 && !data; attempt++) {
                    data = IPSWRangeFetch(url, dataOffset + offset, length, archiveSize, etag, canceled, NULL, NULL, &rangeError);
                    if (data || (canceled && canceled())) break; if (attempt < 4) usleep((useconds_t)(250000u << attempt));
                }
                if (!data) { [work.lock lock]; if (!work.failure) work.failure = rangeError ?: IPSWRangeError(25, @"IPSW component acquisition cancelled"); [work.lock unlock]; break; }
                if (!IPSWRangeWriteAt(descriptor, data.bytes, data.length, offset) || fsync(descriptor) != 0) { [work.lock lock]; if (!work.failure) work.failure = IPSWRangeError(33, @"Writing IPSW component resume data failed"); [work.lock unlock]; break; }
                NSString *sha = IPSWRangeSHA256(data.bytes, data.length); uint64_t totalDone = 0; NSError *jsonError = nil;
                [work.lock lock]; work.hashes[[NSString stringWithFormat:@"%lu", (unsigned long)index]] = sha; work.completed += data.length; totalDone = work.completed;
                NSDictionary *resume = @{ @"member":name, @"etag":etag ?: @"", @"archiveSize":@(archiveSize), @"dataOffset":@(dataOffset), @"compressedSize":@(compressed), @"crc":member[@"crc"], @"chunks":[work.hashes copy] };
                NSData *resumeJSON = [NSJSONSerialization dataWithJSONObject:resume options:0 error:&jsonError];
                BOOL saved = resumeJSON && [resumeJSON writeToURL:marksURL options:NSDataWritingAtomic error:&jsonError]; if (!saved && !work.failure) work.failure = jsonError ?: IPSWRangeError(37, @"Cannot save component resume metadata"); [work.lock unlock];
                if (progress) progress(totalDone, compressed); if (!saved) break;
            }
        }];
    }
    [workers waitUntilAllOperationsAreFinished]; [workers setSuspended:YES]; [workers cancelAllOperations]; [workers setSuspended:NO];
    [work.lock lock]; NSError *workerError = work.failure; uint64_t downloaded = work.completed; BOOL allDone = work.hashes.count == chunkCount; [work.lock unlock];
    if (workerError || !allDone || (canceled && canceled())) { close(descriptor); if (error) *error = workerError ?: IPSWRangeError(25, @"IPSW component acquisition cancelled"); return nil; }
    if (fsync(descriptor) != 0) { close(descriptor); if (error) *error = IPSWRangeError(33, @"Flushing IPSW component resume data failed"); return nil; } close(descriptor);
    if (progress) progress(downloaded, compressed);
    BOOL ok = NO;
    if ([member[@"method"] intValue] == 0) {
        NSError *verificationError = nil;
        ok = IPSWRangeVerifyZIPMember(partURL, member, expectedDigest, canceled, &verificationError);
        if (ok) ok = [NSFileManager.defaultManager moveItemAtURL:partURL toURL:finalURL error:error];
        else if (error) *error = verificationError ?: IPSWRangeError(36, @"Stored IPSW component verification failed");
    } else {
        ok = IPSWRangeStageMember(partURL, 0, finalURL, member, expectedDigest, canceled, progress, error);
    }
    if (!ok) {
        if (error && IPSWRangeShouldDiscardResume(*error)) {
            [NSFileManager.defaultManager removeItemAtURL:partURL error:nil];
            [NSFileManager.defaultManager removeItemAtURL:marksURL error:nil];
        }
        if (error && !*error) *error = IPSWRangeError(36, @"IPSW component validation failed");
        return nil;
    }
    [NSFileManager.defaultManager removeItemAtURL:partURL error:nil]; [NSFileManager.defaultManager removeItemAtURL:marksURL error:nil]; return finalURL;
}

static NSDictionary *IPSWRangeSelectIdentity(NSDictionary *build, NSDictionary *record, NSError **error) {
    NSString *product = [record[@"device"] isKindOfClass:NSString.class] ? record[@"device"] : nil;
    NSString *board = [record[@"board"] isKindOfClass:NSString.class] ? [record[@"board"] lowercaseString] : nil;
    NSArray *supported = [build[@"SupportedProductTypes"] isKindOfClass:NSArray.class] ? build[@"SupportedProductTypes"] : @[];
    if (!product.length || !board.length || ![supported containsObject:product]) { if (error) *error = IPSWRangeError(40, @"IPSW BuildManifest does not support the selected product type"); return nil; }
    NSMutableArray *matches = [NSMutableArray array];
    for (id value in [build[@"BuildIdentities"] isKindOfClass:NSArray.class] ? build[@"BuildIdentities"] : @[]) {
        if (![value isKindOfClass:NSDictionary.class]) continue; NSDictionary *identity = value;
        NSDictionary *info = [identity[@"Info"] isKindOfClass:NSDictionary.class] ? identity[@"Info"] : @{};
        NSString *deviceClass = [info[@"DeviceClass"] isKindOfClass:NSString.class] ? [info[@"DeviceClass"] lowercaseString] : @"";
        NSString *boardConfig = [info[@"BoardConfig"] isKindOfClass:NSString.class] ? [info[@"BoardConfig"] lowercaseString] : @"";
        if (![info[@"RestoreBehavior"] isEqual:@"Erase"] ||
            ![info[@"Variant"] isEqual:@"Customer Erase Install (IPSW)"] ||
            (![@[deviceClass, boardConfig] containsObject:board])) continue;
        if ([info[@"ProductType"] isKindOfClass:NSString.class] && ![info[@"ProductType"] isEqual:product]) continue;
        id manifest = identity[@"Manifest"]; if (![manifest isKindOfClass:NSDictionary.class]) continue;
        [matches addObject:identity];
    }
    if (matches.count != 1) { if (error) *error = IPSWRangeError(41, [NSString stringWithFormat:@"Expected one Erase identity for %@ / %@, found %lu", product, board, (unsigned long)matches.count]); return nil; }
    return matches.firstObject;
}

static NSDictionary *IPSWRangeDownloadComponents(NSDictionary *record, NSURL *folder, BOOL (^canceled)(void),
    void (^progress)(NSString *phase, uint64_t done, uint64_t total), NSError **error) {
    NSURL *url = [record[@"url"] isKindOfClass:NSString.class] ? [NSURL URLWithString:record[@"url"]] : nil;
    NSArray *required = IPSWRequiredComponents(record);
    if (!IPSWRangeAppleURL(url) || !required.count) { if (error) *error = IPSWRangeError(42, @"Selected catalog entry has no safe Apple URL or component plan"); return nil; }
    NSURL *componentDirectory = [folder URLByAppendingPathComponent:@"components" isDirectory:YES];
    if (![NSFileManager.defaultManager createDirectoryAtURL:componentDirectory withIntermediateDirectories:YES attributes:nil error:error]) return nil;
    NSDictionary *archive = IPSWRangeOpenArchive(url, canceled, error);
    if (!archive) return nil;
    NSDictionary *manifestMember = IPSWRangeFindMember(url, archive, @"BuildManifest.plist", canceled, error);
    if (!manifestMember) return nil;
    if (![manifestMember[@"size"] unsignedLongLongValue] ||
        [manifestMember[@"size"] unsignedLongLongValue] > IPSWManifestMaximumSize) {
        if (error) *error = IPSWRangeError(43, @"BuildManifest.plist exceeds the 16 MiB safety limit"); return nil;
    }
    NSData *manifestDigestPin = IPSWRangeDigestData(record[@"buildManifestSHA256"]);
    NSURL *manifestURL = IPSWRangeFetchMember(url, archive, componentDirectory, manifestMember, manifestDigestPin, canceled,
        ^(uint64_t d, uint64_t t) { if (progress) progress(@"BuildManifest", d, t); }, error);
    if (!manifestURL) return nil;
    NSData *data = [NSData dataWithContentsOfURL:manifestURL options:NSDataReadingMappedIfSafe error:error];
    id value = data ? [NSPropertyListSerialization propertyListWithData:data options:NSPropertyListImmutable format:nil error:error] : nil;
    if (![value isKindOfClass:NSDictionary.class]) { if (error && !*error) *error = IPSWRangeError(43, @"Downloaded BuildManifest.plist is invalid"); return nil; }
    NSDictionary *build = value;
    NSString *pinnedManifestHash = [record[@"buildManifestSHA256"] isKindOfClass:NSString.class]
        ? record[@"buildManifestSHA256"] : nil;
    if (pinnedManifestHash.length &&
        ![[IPSWRangeSHA256(data.bytes, data.length) lowercaseString]
            isEqualToString:[pinnedManifestHash lowercaseString]]) {
        if (error) *error = IPSWRangeError(44, @"Apple BuildManifest SHA-256 does not match the pinned catalog entry");
        return nil;
    }
    if (![build[@"ProductBuildVersion"] isEqual:record[@"build"]] || ![build[@"ProductVersion"] isEqual:record[@"version"]]) { if (error) *error = IPSWRangeError(44, @"Apple CDN IPSW build/version does not match the catalog profile"); return nil; }
    NSDictionary *identity = IPSWRangeSelectIdentity(build, record, error); if (!identity) return nil;
    NSDictionary *manifest = identity[@"Manifest"];
    NSArray *components = IPSWComponentsForComponentPlan(record, required, manifest);
    if (!IPSWRangeInstallManifestCopy(manifestURL, folder, data, error)) return nil;
    NSMutableDictionary *componentFiles = [NSMutableDictionary dictionary];
    NSMutableArray<NSString *> *personalizationRequired = [NSMutableArray array];
    NSMutableDictionary *claimedOutputNames = [@{@"buildmanifest.plist":@"BuildManifest.plist",
        @".range-cache":@"reserved cache directory"} mutableCopy];
    for (NSString *component in components) {
        id item = manifest[component]; NSDictionary *info = [item isKindOfClass:NSDictionary.class] && [item[@"Info"] isKindOfClass:NSDictionary.class] ? item[@"Info"] : nil;
        NSString *memberName = [info[@"Path"] isKindOfClass:NSString.class] ? info[@"Path"] : nil;
        if (!memberName.length || !IPSWRangeSafeFileName(memberName)) { if (error) *error = IPSWRangeError(45, [NSString stringWithFormat:@"BuildIdentity %@ is missing a safe path for %@", identity[@"Info"][@"DeviceClass"] ?: @"", component]); return nil; }
        NSString *outputName = IPSWRangeSafeFileName(memberName);
        NSString *outputKey = outputName.precomposedStringWithCanonicalMapping.lowercaseString;
        NSString *previousMember = claimedOutputNames[outputKey];
        if (previousMember && ![previousMember isEqual:memberName]) {
            if (error) *error = IPSWRangeError(48, @"IPSW 组件文件名冲突，已拒绝覆盖"); return nil;
        }
        claimedOutputNames[outputKey] = memberName;
        NSDictionary *zipMember = IPSWRangeFindMember(url, archive, memberName, canceled, error);
        if (!zipMember) {
            if (error) *error = IPSWRangeComponentError(component, memberName, *error);
            return nil;
        }
        id digestValue = [item isKindOfClass:NSDictionary.class] ? item[@"Digest"] : nil;
        NSData *componentDigest = IPSWRangeDigestData(digestValue);
        if (digestValue && !componentDigest) {
            if (error) *error = IPSWRangeError(44, @"Apple BuildManifest component Digest is malformed");
            return nil;
        }
        NSURL *memberURL = IPSWRangeFetchMember(url, archive, componentDirectory, zipMember, componentDigest, canceled,
            ^(uint64_t d, uint64_t t) { if (progress) progress(component, d, t); }, error);
        if (!memberURL) {
            if (error) *error = IPSWRangeComponentError(component, memberName, *error);
            return nil;
        }
        NSFileHandle *head = [NSFileHandle fileHandleForReadingAtPath:memberURL.path]; NSData *magic = [head readDataOfLength:4]; [head closeFile];
        BOOL isAEA = magic.length == 4 && memcmp(magic.bytes, "AEA1", 4) == 0;
        if (IPSWRangeMemberPathUsesAEA(memberName) && !isAEA) {
            [NSFileManager.defaultManager removeItemAtURL:memberURL error:nil];
            if (error) *error = IPSWRangeError(44, [NSString stringWithFormat:
                @"Apple 组件 %@（%@）声明为 AEA1，但暂存正文不是 AEA1 容器", component, memberName]);
            return nil;
        }
        BOOL personalize = [info[@"Personalize"] respondsToSelector:@selector(boolValue)] && [info[@"Personalize"] boolValue];
        if (personalize) [personalizationRequired addObject:component];
        BOOL requiresImage4 = NO;
        id restoreRules = [info[@"RestoreRequestRules"] isKindOfClass:NSArray.class] ? info[@"RestoreRequestRules"] : @[];
        for (id value in restoreRules) {
            NSDictionary *rule = [value isKindOfClass:NSDictionary.class] ? value : nil;
            NSDictionary *conditions = [rule[@"Conditions"] isKindOfClass:NSDictionary.class] ? rule[@"Conditions"] : @{};
            if ([conditions[@"ApRequiresImage4"] isEqual:@YES]) { requiresImage4 = YES; break; }
        }
        NSString *manifestDigest = [digestValue isKindOfClass:NSData.class]
            ? [digestValue base64EncodedStringWithOptions:0]
            : [digestValue isKindOfClass:NSString.class] ? digestValue : @"";
        NSMutableDictionary *componentInfo = [@{ @"member":memberName, @"file":memberURL.lastPathComponent,
            @"bytes":zipMember[@"size"], @"zipCRC32":zipMember[@"crc"],
            @"container":isAEA ? @"AEA1" : @"plain", @"needsAEAKey":@(isAEA),
            @"personalize":@(personalize), @"requiresImage4":@(requiresImage4),
            @"manifestDigest":manifestDigest } mutableCopy];
        if (isAEA) {
            NSString *sidecarName = [memberURL.lastPathComponent stringByAppendingString:@".aea-metadata.json"];
            NSString *sidecarKey = sidecarName.precomposedStringWithCanonicalMapping.lowercaseString;
            NSString *previousSidecar = claimedOutputNames[sidecarKey];
            if (previousSidecar && ![previousSidecar isEqual:memberName]) {
                if (error) *error = IPSWRangeError(48, @"AEA 元数据文件名与其他 IPSW 组件冲突"); return nil;
            }
            claimedOutputNames[sidecarKey] = memberName;
            NSError *metadataError = nil;
            NSDictionary *aeaMetadata = IPSWRangeAEAMetadata(memberURL, &metadataError);
            if (!aeaMetadata) { if (error) *error = metadataError; return nil; }
            componentInfo[@"aeaMetadata"] = aeaMetadata;
            NSURL *metadataURL = [componentDirectory URLByAppendingPathComponent:
                [memberURL.lastPathComponent stringByAppendingString:@".aea-metadata.json"]];
            NSData *metadataData = [NSJSONSerialization dataWithJSONObject:aeaMetadata options:NSJSONWritingPrettyPrinted error:error];
            if (!metadataData || ![metadataData writeToURL:metadataURL options:NSDataWritingAtomic error:error]) return nil;
            componentInfo[@"aeaMetadataFile"] = metadataURL.lastPathComponent;
        }
        componentFiles[component] = componentInfo.copy;
    }
    BOOL needsAEA = NO; for (NSDictionary *component in componentFiles.allValues) needsAEA |= [component[@"needsAEAKey"] boolValue];
    NSString *manifestSHA256 = IPSWRangeSHA256(data.bytes, data.length);
    NSDictionary *receipt = @{ @"schema":@1, @"stagingRevision":@(IPSWRangeStagingRevision),
        @"profile":record[@"profile"] ?: @"", @"product":record[@"device"],
        @"board":record[@"board"], @"version":record[@"version"], @"build":record[@"build"],
        @"identity":identity[@"Info"] ?: @{}, @"components":componentFiles,
        @"manifestSHA256":manifestSHA256, @"personalizationRequiredComponents":personalizationRequired,
        @"requiresAEAKeyService":@(needsAEA),
        @"appleBootAuthorizationVerified":@NO, @"bootable":@NO,
        @"reason":@"按 Apple BuildManifest 检查设备身份并校验了 IPSW ZIP CRC；Personalize 成员仍是未个性化的原始组件。AEA 解密、OS/SystemOS 卷生成、UEFI/DarwinBoot、Apple 根验证和 SpringBoard 启动均未完成。" };
    NSData *receiptData = [NSJSONSerialization dataWithJSONObject:receipt options:NSJSONWritingPrettyPrinted error:error];
    NSURL *receiptURL = [folder URLByAppendingPathComponent:@"modern-components.json"];
    if (!receiptData || ![receiptData writeToURL:receiptURL options:NSDataWritingAtomic error:error]) return nil;
    return receipt;
}
