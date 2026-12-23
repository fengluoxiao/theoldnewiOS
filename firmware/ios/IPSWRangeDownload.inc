// GPL-2.0-or-later. Selective IPSW member acquisition via Apple's HTTP Range API.
// This downloads only the component bytes named by BuildManifest. It does not
// decrypt AEA, build an ESP, or mark a firmware directory bootable.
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

static NSError *IPSWRangeError(NSInteger code, NSString *message) {
    return [NSError errorWithDomain:@"IPSWRange" code:code userInfo:@{NSLocalizedDescriptionKey:message ?: @"IPSW range request failed"}];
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

static NSDictionary *IPSWRangeFindMember(NSURL *url, NSString *name, BOOL (^canceled)(void), uint64_t *archiveSize, NSString **etag, NSError **error) {
    uint64_t total = 0; NSData *probe = IPSWRangeFetch(url, 0, 1, 0, nil, canceled, &total, etag, error); if (!probe) return nil;
    uint64_t tailLength = MIN(total, 65536); NSData *tail = IPSWRangeFetch(url, total - tailLength, tailLength, total, *etag, canceled, NULL, NULL, error); if (!tail) return nil;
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
        uint64_t zOffset = IPSWRangeU64(bytes + eocd - 12); NSData *z = IPSWRangeFetch(url, zOffset, 56, total, *etag, canceled, NULL, NULL, error); if (!z || z.length < 56 || IPSWRangeU32(z.bytes) != 0x06064b50) { if (error && !*error) *error = IPSWRangeError(16, @"IPSW ZIP64 end record is invalid"); return nil; }
        if (IPSWRangeU32((const uint8_t *)z.bytes + 16) != 0 || IPSWRangeU32((const uint8_t *)z.bytes + 20) != 0 ||
            IPSWRangeU64((const uint8_t *)z.bytes + 24) != IPSWRangeU64((const uint8_t *)z.bytes + 32)) {
            if (error) *error = IPSWRangeError(15, @"Multi-disk ZIP64 IPSW archives are not supported"); return nil;
        }
        expectedEntries = IPSWRangeU64((const uint8_t *)z.bytes + 32);
        cdSize = IPSWRangeU64((const uint8_t *)z.bytes + 40); cdOffset = IPSWRangeU64((const uint8_t *)z.bytes + 48);
    }
    if (!cdSize || cdSize > (16ull << 20) || cdOffset > total || cdSize > total - cdOffset) { if (error) *error = IPSWRangeError(17, @"IPSW central directory size or offset is invalid"); return nil; }
    NSData *central = IPSWRangeFetch(url, cdOffset, cdSize, total, *etag, canceled, NULL, NULL, error); if (!central) return nil;
    const uint8_t *p = central.bytes; NSUInteger at = 0; uint64_t parsedEntries = 0; NSDictionary *found = nil;
    while (at + 46 <= central.length && IPSWRangeU32(p + at) == 0x02014b50) { NSDictionary *entry = IPSWRangeMember(name, p + at, central.length - at, error); if (!entry) return nil;
        if ([entry[@"name"] isEqual:name]) { if (found) { if (error) *error = IPSWRangeError(18, @"IPSW ZIP contains a duplicate required member"); return nil; } found = entry; }
        NSUInteger step = [entry[@"recordLength"] unsignedIntegerValue]; if (!step || step > central.length - at) { if (error) *error = IPSWRangeError(19, @"IPSW central directory entry extends past its range"); return nil; } at += step; parsedEntries++;
    }
    if (parsedEntries != expectedEntries || at != central.length) { if (error) *error = IPSWRangeError(19, @"IPSW central directory record count/length is inconsistent"); return nil; }
    if (!found) { if (error) *error = IPSWRangeError(20, [NSString stringWithFormat:@"IPSW is missing required member %@", name]); return nil; }
    uint64_t header = [found[@"header"] unsignedLongLongValue]; NSData *localFixed = IPSWRangeFetch(url, header, 30, total, *etag, canceled, NULL, NULL, error);
    if (!localFixed || localFixed.length != 30 || IPSWRangeU32(localFixed.bytes) != 0x04034b50) { if (error && !*error) *error = IPSWRangeError(21, @"IPSW ZIP local header is invalid"); return nil; }
    const uint8_t *fixed = localFixed.bytes; uint16_t localNameLength = IPSWRangeU16(fixed + 26), localExtraLength = IPSWRangeU16(fixed + 28);
    if (!localNameLength || localNameLength > 4096 || IPSWRangeU16(fixed + 6) != [found[@"flags"] unsignedShortValue] ||
        IPSWRangeU16(fixed + 8) != [found[@"method"] unsignedShortValue]) { if (error) *error = IPSWRangeError(21, @"IPSW ZIP local and central headers disagree"); return nil; }
    uint64_t localLength = 30ull + localNameLength + localExtraLength;
    if (header > total || localLength > total - header) { if (error) *error = IPSWRangeError(22, @"IPSW local header exceeds archive bounds"); return nil; }
    NSData *local = IPSWRangeFetch(url, header, localLength, total, *etag, canceled, NULL, NULL, error);
    NSData *expectedName = [name dataUsingEncoding:NSUTF8StringEncoding];
    if (!local || local.length != localLength || expectedName.length != localNameLength ||
        memcmp((const uint8_t *)local.bytes + 30, expectedName.bytes, localNameLength) != 0) { if (error && !*error) *error = IPSWRangeError(21, @"IPSW ZIP local entry name disagrees with central directory"); return nil; }
    uint64_t dataOffset = header + localLength;
    if (dataOffset > total || [found[@"compressed"] unsignedLongLongValue] > total - dataOffset) { if (error) *error = IPSWRangeError(22, @"IPSW member range exceeds archive bounds"); return nil; }
    NSMutableDictionary *result = [found mutableCopy]; result[@"data"] = @(dataOffset); if (archiveSize) *archiveSize = total; return result;
}

static NSString *IPSWRangeSafeFileName(NSString *name) {
    if (!name.length || [name hasPrefix:@"/"] || [name containsString:@"\\"] || [name containsString:@":"] || [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location != NSNotFound) return nil;
    for (NSString *part in name.pathComponents) if ([part isEqual:@"."] || [part isEqual:@".."] || !part.length) return nil;
    return name.lastPathComponent;
}

static BOOL IPSWRangeInflate(NSURL *compressedURL, NSURL *outputURL, NSDictionary *member, BOOL (^canceled)(void), NSError **error) {
    NSString *temporary = [outputURL.path stringByAppendingString:@".partial"]; FILE *input = fopen(compressedURL.fileSystemRepresentation, "rb"); FILE *output = fopen(temporary.fileSystemRepresentation, "wb");
    if (!input || !output) { if (input) fclose(input); if (output) fclose(output); if (error) *error = IPSWRangeError(23, @"Could not open component staging files"); return NO; }
    uint32_t crc = crc32(0L, Z_NULL, 0); uint64_t written = 0; BOOL ok = YES; uint8_t *in = malloc(1 << 20), *out = malloc(1 << 20);
    if (!in || !out) { ok = NO; if (error) *error = IPSWRangeError(24, @"Not enough memory to verify a component"); }
    if (ok && [member[@"method"] intValue] == 0) {
        while (ok) { if (canceled && canceled()) { ok = NO; if (error) *error = IPSWRangeError(25, @"IPSW component acquisition cancelled"); break; } size_t n = fread(in, 1, 1 << 20, input); if (!n) { if (ferror(input)) { ok = NO; if (error) *error = IPSWRangeError(26, @"Component staging read failed"); } break; } if (fwrite(in, 1, n, output) != n) { ok = NO; if (error) *error = IPSWRangeError(27, @"Component staging write failed"); break; } crc = crc32(crc, in, (uInt)n); written += n; }
    } else if (ok) {
        z_stream stream = {0}; BOOL initialized = inflateInit2(&stream, -MAX_WBITS) == Z_OK;
        if (!initialized) { ok = NO; if (error) *error = IPSWRangeError(28, @"Could not initialize ZIP deflate decoder"); }
        int status = Z_OK;
        while (ok && status != Z_STREAM_END) {
            if (canceled && canceled()) { ok = NO; if (error) *error = IPSWRangeError(25, @"IPSW component acquisition cancelled"); break; }
            size_t n = fread(in, 1, 1 << 20, input);
            if (!n) { if (ferror(input)) { ok = NO; if (error) *error = IPSWRangeError(26, @"Component staging read failed"); } else if (status != Z_STREAM_END) { ok = NO; if (error) *error = IPSWRangeError(29, @"IPSW ZIP deflate stream ended before its final block"); } break; }
            stream.next_in = in; stream.avail_in = (uInt)n;
            do { stream.next_out = out; stream.avail_out = 1 << 20; status = inflate(&stream, Z_NO_FLUSH); if (status != Z_OK && status != Z_STREAM_END) { ok = NO; if (error) *error = IPSWRangeError(29, @"IPSW ZIP deflate stream is corrupt"); break; } size_t produced = (1 << 20) - stream.avail_out; if (produced && fwrite(out, 1, produced, output) != produced) { ok = NO; if (error) *error = IPSWRangeError(27, @"Component staging write failed"); break; } crc = crc32(crc, out, (uInt)produced); written += produced; if (status == Z_STREAM_END && stream.avail_in != 0) { ok = NO; if (error) *error = IPSWRangeError(29, @"IPSW ZIP deflate stream has unexpected trailing bytes"); break; } } while (ok && (stream.avail_in || stream.avail_out == 0));
        }
        if (initialized) inflateEnd(&stream);
    }
    if (in) free(in); if (out) free(out); if (fclose(input) != 0) ok = NO; if (fflush(output) != 0 || fsync(fileno(output)) != 0) ok = NO; if (fclose(output) != 0) ok = NO;
    if (ok && (written != [member[@"size"] unsignedLongLongValue] || crc != [member[@"crc"] unsignedIntValue])) { ok = NO; if (error) *error = IPSWRangeError(30, @"IPSW component uncompressed size or CRC32 mismatch"); }
    if (ok) { if ([NSFileManager.defaultManager fileExistsAtPath:outputURL.path]) [NSFileManager.defaultManager removeItemAtURL:outputURL error:nil]; if (![NSFileManager.defaultManager moveItemAtPath:temporary toPath:outputURL.path error:error]) ok = NO; }
    if (!ok) [NSFileManager.defaultManager removeItemAtPath:temporary error:nil]; return ok;
}

static BOOL IPSWRangeVerifyPlainFile(NSURL *fileURL, NSDictionary *member) {
    NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:fileURL.path error:nil];
    if ([attributes[NSFileSize] unsignedLongLongValue] != [member[@"size"] unsignedLongLongValue]) return NO;
    FILE *file = fopen(fileURL.fileSystemRepresentation, "rb"); if (!file) return NO;
    uint8_t *buffer = malloc(1 << 20); if (!buffer) { fclose(file); return NO; }
    uint32_t crc = crc32(0L, Z_NULL, 0); BOOL ok = YES; size_t count;
    while ((count = fread(buffer, 1, 1 << 20, file)) > 0) crc = crc32(crc, buffer, (uInt)count);
    if (ferror(file)) ok = NO; free(buffer); fclose(file);
    return ok && crc == [member[@"crc"] unsignedIntValue];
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

static NSURL *IPSWRangeFetchMember(NSURL *url, NSURL *directory, NSString *name, BOOL (^canceled)(void),
    void (^progress)(uint64_t done, uint64_t total), NSError **error) {
    if (!IPSWRangeSafeFileName(name)) { if (error) *error = IPSWRangeError(31, @"Unsafe IPSW member filename"); return nil; }
    uint64_t archiveSize = 0; NSString *etag = nil; NSDictionary *member = IPSWRangeFindMember(url, name, canceled, &archiveSize, &etag, error); if (!member) return nil;
    NSString *fileName = IPSWRangeSafeFileName(name); NSURL *finalURL = [directory URLByAppendingPathComponent:fileName];
    if ([NSFileManager.defaultManager fileExistsAtPath:finalURL.path]) { if (IPSWRangeVerifyPlainFile(finalURL, member)) { if (progress) progress([member[@"compressed"] unsignedLongLongValue], [member[@"compressed"] unsignedLongLongValue]); return finalURL; } [NSFileManager.defaultManager removeItemAtURL:finalURL error:nil]; }
    NSURL *cache = [directory URLByAppendingPathComponent:@".range-cache" isDirectory:YES]; if (![NSFileManager.defaultManager createDirectoryAtURL:cache withIntermediateDirectories:YES attributes:nil error:error]) return nil;
    NSData *hashData = [name dataUsingEncoding:NSUTF8StringEncoding]; uint8_t digest[CC_SHA256_DIGEST_LENGTH]; CC_SHA256(hashData.bytes, (CC_LONG)hashData.length, digest); NSMutableString *hex = [NSMutableString string]; for (unsigned i = 0; i < sizeof(digest); i++) [hex appendFormat:@"%02x", digest[i]];
    NSURL *partURL = [cache URLByAppendingPathComponent:[hex stringByAppendingString:@".zip-part"]]; NSURL *marksURL = [cache URLByAppendingPathComponent:[hex stringByAppendingString:@".resume.json"]];
    uint64_t compressed = [member[@"compressed"] unsignedLongLongValue], dataOffset = [member[@"data"] unsignedLongLongValue]; const uint64_t chunkSize = IPSW_RANGE_MEMBER_CHUNK_SIZE;
    if (compressed > (64ull << 30) || [member[@"size"] unsignedLongLongValue] > (64ull << 30)) {
        if (error) *error = IPSWRangeError(39, @"IPSW component exceeds the 64 GiB safety bound"); return nil;
    }
    if (!compressed || ![member[@"size"] unsignedLongLongValue]) { if (error) *error = IPSWRangeError(38, @"Required IPSW component is empty"); return nil; }
    NSUInteger chunkCount = (NSUInteger)((compressed + chunkSize - 1) / chunkSize);
    NSDictionary *old = [NSJSONSerialization JSONObjectWithData:[NSData dataWithContentsOfURL:marksURL] ?: [NSData data] options:0 error:nil];
    NSDictionary *oldChunks = [old[@"chunks"] isKindOfClass:NSDictionary.class] ? old[@"chunks"] : @{};
    BOOL sameArchive = [old[@"etag"] isEqual:etag ?: @""] && [old[@"member"] isEqual:name] &&
        [old[@"archiveSize"] unsignedLongLongValue] == archiveSize && [old[@"dataOffset"] unsignedLongLongValue] == dataOffset &&
        [old[@"compressedSize"] unsignedLongLongValue] == compressed && [old[@"crc"] unsignedIntValue] == [member[@"crc"] unsignedIntValue];
    int descriptor = open(partURL.fileSystemRepresentation, O_CREAT | O_RDWR, 0600);
    if (descriptor < 0 || ftruncate(descriptor, (off_t)compressed) != 0) { if (descriptor >= 0) close(descriptor); if (error) *error = IPSWRangeError(32, @"Cannot open IPSW component resume file"); return nil; }
    NSMutableDictionary *verifiedChunks = [NSMutableDictionary dictionary]; NSMutableArray<NSNumber *> *pendingChunks = [NSMutableArray array]; uint64_t completed = 0;
    for (NSUInteger i = 0; i < chunkCount; i++) {
        uint64_t offset = (uint64_t)i * chunkSize; size_t length = (size_t)MIN(chunkSize, compressed - offset); NSString *key = [NSString stringWithFormat:@"%lu", (unsigned long)i];
        NSString *expectedHash = sameArchive && [oldChunks[key] isKindOfClass:NSString.class] ? oldChunks[key] : nil;
        NSString *actualHash = expectedHash ? IPSWRangeHashAt(descriptor, length, offset) : nil;
        if (expectedHash.length && [expectedHash isEqual:actualHash]) { verifiedChunks[key] = expectedHash; completed += length; }
        else [pendingChunks addObject:@(i)];
    }
    uint64_t plainSize = [member[@"size"] unsignedLongLongValue]; uint64_t outputExtra = [member[@"method"] intValue] == 0 ? 0 : plainSize;
    uint64_t requiredFree = compressed - completed;
    requiredFree = requiredFree > UINT64_MAX - outputExtra - (256ull << 20) ? UINT64_MAX : requiredFree + outputExtra + (256ull << 20);
    NSDictionary *filesystem = [NSFileManager.defaultManager attributesOfFileSystemForPath:directory.path error:error];
    if (!filesystem || [filesystem[NSFileSystemFreeSize] unsignedLongLongValue] < requiredFree) {
        close(descriptor); if (error && !*error) *error = IPSWRangeError(34, [NSString stringWithFormat:@"Not enough free storage for %@: need approximately %@", fileName, [NSByteCountFormatter stringFromByteCount:(int64_t)MIN(requiredFree, INT64_MAX) countStyle:NSByteCountFormatterCountStyleFile]]);
        return nil;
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
        ok = IPSWRangeVerifyPlainFile(partURL, member);
        if (ok) ok = [NSFileManager.defaultManager moveItemAtURL:partURL toURL:finalURL error:error];
        else if (error) *error = IPSWRangeError(35, @"Stored IPSW component failed size or CRC32 validation");
    } else ok = IPSWRangeInflate(partURL, finalURL, member, canceled, error);
    if (!ok) {
        BOOL wasCanceled = canceled && canceled();
        if (!wasCanceled && error && *error && [[*error domain] isEqual:@"IPSWRange"] && ([*error code] == 35 || [*error code] == 30 || [*error code] == 29)) {
            [NSFileManager.defaultManager removeItemAtURL:partURL error:nil];
            [NSFileManager.defaultManager removeItemAtURL:marksURL error:nil];
        }
        if (error && !*error) *error = IPSWRangeError(36, @"IPSW component validation failed"); return nil;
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
    NSURL *manifestURL = IPSWRangeFetchMember(url, componentDirectory, @"BuildManifest.plist", canceled, ^(uint64_t d, uint64_t t) { if (progress) progress(@"BuildManifest", d, t); }, error);
    if (!manifestURL) return nil;
    NSData *data = [NSData dataWithContentsOfURL:manifestURL options:NSDataReadingMappedIfSafe error:error];
    id value = data ? [NSPropertyListSerialization propertyListWithData:data options:NSPropertyListImmutable format:nil error:error] : nil;
    if (![value isKindOfClass:NSDictionary.class]) { if (error && !*error) *error = IPSWRangeError(43, @"Downloaded BuildManifest.plist is invalid"); return nil; }
    NSDictionary *build = value;
    if (![build[@"ProductBuildVersion"] isEqual:record[@"build"]] || ![build[@"ProductVersion"] isEqual:record[@"version"]]) { if (error) *error = IPSWRangeError(44, @"Apple CDN IPSW build/version does not match the catalog profile"); return nil; }
    NSDictionary *identity = IPSWRangeSelectIdentity(build, record, error); if (!identity) return nil;
    NSDictionary *manifest = identity[@"Manifest"]; NSMutableDictionary *componentFiles = [NSMutableDictionary dictionary];
    NSArray *components = required;
    for (NSString *component in components) {
        id item = manifest[component]; NSDictionary *info = [item isKindOfClass:NSDictionary.class] && [item[@"Info"] isKindOfClass:NSDictionary.class] ? item[@"Info"] : nil;
        NSString *memberName = [info[@"Path"] isKindOfClass:NSString.class] ? info[@"Path"] : nil;
        if (!memberName.length || !IPSWRangeSafeFileName(memberName)) { if (error) *error = IPSWRangeError(45, [NSString stringWithFormat:@"BuildIdentity %@ is missing a safe path for %@", identity[@"Info"][@"DeviceClass"] ?: @"", component]); return nil; }
        __block uint64_t base = 0; __block uint64_t full = 0;
        NSURL *memberURL = IPSWRangeFetchMember(url, componentDirectory, memberName, canceled, ^(uint64_t d, uint64_t t) { full = t; if (progress) progress(component, base + d, base + full); }, error);
        if (!memberURL) return nil;
        base += full;
        NSFileHandle *head = [NSFileHandle fileHandleForReadingAtPath:memberURL.path]; NSData *magic = [head readDataOfLength:4]; [head closeFile];
        BOOL isAEA = magic.length == 4 && memcmp(magic.bytes, "AEA1", 4) == 0;
        NSMutableDictionary *componentInfo = [@{ @"member":memberName, @"file":memberURL.lastPathComponent,
            @"bytes":@([[NSFileManager.defaultManager attributesOfItemAtPath:memberURL.path error:nil][NSFileSize] unsignedLongLongValue]),
            @"container":isAEA ? @"AEA1" : @"plain", @"needsAEAKey":@(isAEA) } mutableCopy];
        if (isAEA) {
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
    NSURL *extracted = [folder URLByAppendingPathComponent:@"extracted" isDirectory:YES];
    if (![NSFileManager.defaultManager createDirectoryAtURL:extracted withIntermediateDirectories:YES attributes:nil error:error]) return nil;
    NSURL *manifestCopy = [extracted URLByAppendingPathComponent:@"BuildManifest.plist"];
    if (![NSFileManager.defaultManager fileExistsAtPath:manifestCopy.path] && ![NSFileManager.defaultManager copyItemAtURL:manifestURL toURL:manifestCopy error:error]) return nil;
    BOOL needsAEA = NO; for (NSDictionary *component in componentFiles.allValues) needsAEA |= [component[@"needsAEAKey"] boolValue];
    NSDictionary *receipt = @{ @"schema":@1, @"profile":record[@"profile"] ?: @"", @"product":record[@"device"],
        @"board":record[@"board"], @"version":record[@"version"], @"build":record[@"build"],
        @"identity":identity[@"Info"] ?: @{}, @"components":componentFiles,
        @"requiresAEAKeyService":@(needsAEA),
        @"bootable":@NO, @"reason":@"Apple IPSW members downloaded and ZIP CRC checked; AEA decryption, UniXNU payload preparation and format-2 image generation remain required" };
    NSData *receiptData = [NSJSONSerialization dataWithJSONObject:receipt options:NSJSONWritingPrettyPrinted error:error];
    NSURL *receiptURL = [folder URLByAppendingPathComponent:@"modern-components.json"];
    if (!receiptData || ![receiptData writeToURL:receiptURL options:NSDataWritingAtomic error:error]) return nil;
    return receipt;
}
