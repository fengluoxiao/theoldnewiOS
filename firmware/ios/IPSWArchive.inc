// GPL-2.0-or-later. Streaming IPSW ZIP validation and extraction.
#import "miniz.h"
#import "ZIPPath.h"
#import <fcntl.h>

static BOOL CopyIPSWFile(NSURL *source, NSURL *destination, BOOL (^canceled)(void),
                         void (^progress)(uint64_t,uint64_t), NSError **error) {
    uint64_t total = [[NSFileManager.defaultManager attributesOfItemAtPath:source.path error:error] fileSize];
    if (*error) return NO;
    FILE *input = fopen(source.fileSystemRepresentation,"rb");
    int fd = input ? open(destination.fileSystemRepresentation,O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW,0600) : -1;
    FILE *output = fd < 0 ? NULL : fdopen(fd,"wb");
    if (!output && fd >= 0) close(fd);
    uint8_t *buffer = malloc(1024*1024); uint64_t done = 0;
    BOOL ok = input && output && buffer;
    if (ok) progress(0,total);
    while (ok && !canceled()) {
        size_t size = fread(buffer,1,1024*1024,input);
        if (!size) { ok = !ferror(input); break; }
        if (fwrite(buffer,1,size,output) != size) { ok = NO; break; }
        done += size; progress(done,total);
    }
    if (input) fclose(input); if (output && fclose(output)) ok = NO; free(buffer);
    ok = ok && !canceled() && done == total;
    if (!ok) {
        if (fd >= 0) [NSFileManager.defaultManager removeItemAtURL:destination error:nil];
        *error = Failure(canceled() ? @"已停止导入 IPSW" : @"复制 IPSW 失败");
    }
    return ok;
}

@interface IPSWExtractSink : NSObject
@property(nonatomic) FILE *file;
@property(nonatomic) uint64_t written;
@property(nonatomic) uint64_t base;
@property(nonatomic) uint64_t total;
@property(nonatomic, copy) BOOL (^canceled)(void);
@property(nonatomic, copy) void (^progress)(uint64_t, uint64_t);
@end
@implementation IPSWExtractSink @end
static size_t IPSWWrite(void *opaque, mz_uint64 offset, const void *bytes, size_t size) {
    IPSWExtractSink *sink = (__bridge IPSWExtractSink *)opaque;
    if (sink.canceled() || offset != sink.written) return 0;
    size_t count = fwrite(bytes, 1, size, sink.file);
    sink.written += count;
    sink.progress(sink.base + sink.written, sink.total);
    return count;
}
static BOOL ExtractIPSW(NSURL *archive, NSURL *destination, BOOL (^canceled)(void),
                        void (^progress)(uint64_t, uint64_t), NSError **error) {
    mz_zip_archive zip = {0};
    if (!mz_zip_reader_init_file(&zip, archive.fileSystemRepresentation, 0)) {
        *error = Failure(@"无法读取 IPSW 压缩包"); return NO;
    }
    BOOL ok = YES;
    uint64_t total = 0, completed = 0;
    mz_uint count = mz_zip_reader_get_num_files(&zip);
    NSMutableArray<NSString *> *names = [NSMutableArray array];
    NSMutableSet *unique = [NSMutableSet set];
    if (!count || count > 50000) ok = NO;
    for (mz_uint index = 0; ok && index < count; index++) {
        mz_zip_archive_file_stat entry;
        if (canceled() || !mz_zip_reader_file_stat(&zip, index, &entry)) { ok = NO; break; }
        mz_uint length = mz_zip_reader_get_filename(&zip, index, NULL, 0);
        if (!length || length > 1025) { ok = NO; break; }
        char name[1025];
        if (mz_zip_reader_get_filename(&zip, index, name, sizeof(name)) != length ||
            !onios_zip_path_valid(name, length - 1)) { ok = NO; break; }
        NSString *path = [[NSString alloc] initWithBytes:name length:length - 1 encoding:NSUTF8StringEncoding];
        NSString *key = [[path stringByStandardizingPath].precomposedStringWithCanonicalMapping lowercaseString];
        mode_t kind = (entry.m_external_attr >> 16) & S_IFMT;
        if (!path || [unique containsObject:key] || entry.m_is_encrypted || !entry.m_is_supported ||
            (kind && kind != S_IFREG && kind != S_IFDIR) ||
            (kind == S_IFDIR && !entry.m_is_directory) ||
            entry.m_uncomp_size > (UINT64_C(16) << 30) || total > (UINT64_C(32) << 30) - entry.m_uncomp_size) {
            ok = NO; break;
        }
        [unique addObject:key]; [names addObject:path]; total += entry.m_uncomp_size;
    }
    NSNumber *available = nil;
    [archive getResourceValue:&available forKey:NSURLVolumeAvailableCapacityForImportantUsageKey error:nil];
    if (ok && available && available.unsignedLongLongValue < total + 64 * 1024 * 1024) {
        *error = Failure(@"剩余空间不足，无法解压 IPSW"); ok = NO;
    }
    if (ok) ok = [NSFileManager.defaultManager createDirectoryAtURL:destination withIntermediateDirectories:NO attributes:nil error:error];
    if (ok) progress(0, total);
    // Keep errors strongly owned across the per-entry autorelease pools.
    // The caller's autoreleasing NSError** is written only outside those pools.
    NSError *entryError = nil;
    for (mz_uint index = 0; ok && index < count; index++) {
        @autoreleasepool {
            mz_zip_archive_file_stat entry;
            if (canceled() || !mz_zip_reader_file_stat(&zip, index, &entry)) { ok = NO; break; }
            NSURL *output = [destination URLByAppendingPathComponent:names[index]];
            NSURL *directory = entry.m_is_directory ? output : output.URLByDeletingLastPathComponent;
            if (![NSFileManager.defaultManager createDirectoryAtURL:directory withIntermediateDirectories:YES attributes:nil error:&entryError]) { ok = NO; break; }
            if (entry.m_is_directory) continue;
            int fd = open(output.fileSystemRepresentation, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
            FILE *file = fd < 0 ? NULL : fdopen(fd, "wb");
            if (!file) { if (fd >= 0) close(fd); ok = NO; break; }
            IPSWExtractSink *sink = [IPSWExtractSink new];
            sink.file = file; sink.base = completed; sink.total = total;
            sink.canceled = canceled; sink.progress = progress;
            // miniz validates uncompressed size and CRC while streaming to disk.
            ok = mz_zip_reader_extract_to_callback(&zip, index, IPSWWrite, (__bridge void *)sink, 0) &&
                 sink.written == entry.m_uncomp_size;
            if (fclose(file) != 0) ok = NO;
            completed += sink.written;
        }
    }
    mz_zip_reader_end(&zip);
    if (ok && canceled()) ok = NO;
    if (ok) {
        id manifest = nil;
        for (NSString *name in @[@"BuildManifest.plist", @"Restore.plist"]) {
            NSURL *url = [destination URLByAppendingPathComponent:name];
            NSDictionary *attributes = [NSFileManager.defaultManager attributesOfItemAtPath:url.path error:nil];
            if (attributes && [attributes fileSize] < 16 * 1024 * 1024) {
                NSData *data = [NSData dataWithContentsOfURL:url];
                if (!data) continue;
                manifest = [NSPropertyListSerialization propertyListWithData:data options:NSPropertyListImmutable format:nil error:nil];
                if ([manifest isKindOfClass:NSDictionary.class]) break;
            }
        }
        if (![manifest isKindOfClass:NSDictionary.class]) { *error = Failure(@"压缩包中没有有效的 IPSW 恢复清单"); ok = NO; }
    }
    if (!ok) {
        // destination is a new private UUID directory, never an existing user folder.
        [NSFileManager.defaultManager removeItemAtURL:destination error:nil];
        if (!*error) *error = entryError ?: Failure(canceled() ? @"已取消解压，下载的 IPSW 已保留" : @"IPSW 解压或 CRC 校验失败");
    }
    if (ok) progress(completed, total);
    return ok;
}

