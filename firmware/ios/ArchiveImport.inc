// GPL-2.0-or-later. Restore the documented LightTouch format-2 sparse data
// container. No guest code is executed or recompiled by this importer.
static NSString *Digest(NSData *data) {
    unsigned char bytes[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data.bytes, (CC_LONG)data.length, bytes);
    NSMutableString *hex = [NSMutableString stringWithCapacity:64];
    for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++) [hex appendFormat:@"%02x", bytes[i]];
    return hex;
}

static BOOL RestoreArchive(NSURL *source, NSURL *destination, NSError **error) {
    NSFileManager *fm = NSFileManager.defaultManager;
    NSURL *indexURL = Component(source, @"index.json", NO, error);
    NSData *indexData = indexURL ? [NSData dataWithContentsOfURL:indexURL options:0 error:error] : nil;
    NSDictionary *index = indexData ? [NSJSONSerialization JSONObjectWithData:indexData options:0 error:error] : nil;
    if (![index isKindOfClass:NSDictionary.class] || ![index[@"format"] isEqual:@2] ||
        ![index[@"files"] isKindOfClass:NSArray.class] || ![index[@"images"] isKindOfClass:NSArray.class] ||
        ![index[@"chunkBytes"] isKindOfClass:NSNumber.class] || [index[@"chunkBytes"] unsignedLongLongValue] != 1048576) {
        if (!*error) *error = Failure(@"不支持的稀疏固件格式"); return NO;
    }
    NSURL *lockURL = Component(source, @"files/device.lock.json", NO, error);
    NSData *lockData = lockURL ? [NSData dataWithContentsOfURL:lockURL options:0 error:error] : nil;
    NSDictionary *lock = lockData ? [NSJSONSerialization JSONObjectWithData:lockData options:0 error:error] : nil;
    if (![lock isKindOfClass:NSDictionary.class] || ![lock[@"board"] isEqual:@"n72ap"] ||
        ![lock[@"boot_strategy"] isEqual:@"iboot"]) {
        if (!*error) *error = Failure(@"本批仅导入 n72ap 的直接 iBoot 固件"); return NO;
    }
    if (![fm createDirectoryAtURL:destination withIntermediateDirectories:YES attributes:nil error:error]) return NO;
    NSSet *allowedFiles = [NSSet setWithArray:@[@"device.lock.json", @"identity.json", @"gid-blobs.bin",
                                             @"iBoot.bin", @"nor.bin", @"nand/geometry.json"]];
    for (id record in index[@"files"]) {
        if (![record isKindOfClass:NSDictionary.class] || ![allowedFiles containsObject:record[@"name"]]) {
            *error = Failure(@"固件含当前不支持的组件"); return NO;
        }
        NSString *name = record[@"name"];
        NSURL *input = Component(source, [@"files" stringByAppendingPathComponent:name], NO, error);
        if (!input) return NO;
        NSDictionary *attributes = [fm attributesOfItemAtPath:input.path error:error];
        if (!attributes || [attributes[NSFileSize] unsignedLongLongValue] > 32 * 1024 * 1024) {
            if (!*error) *error = Failure(@"固件组件大小无效"); return NO;
        }
        NSData *data = [NSData dataWithContentsOfURL:input options:0 error:error];
        if (!data) return NO;
        if (![record[@"size"] isKindOfClass:NSNumber.class] || data.length != [record[@"size"] unsignedLongLongValue] ||
            ![Digest(data) isEqual:record[@"sha256"]]) {
            *error = Failure(@"固件组件校验失败"); return NO;
        }
        NSURL *output = [destination URLByAppendingPathComponent:name];
        if (![fm createDirectoryAtURL:output.URLByDeletingLastPathComponent withIntermediateDirectories:YES attributes:nil error:error] ||
            ![data writeToURL:output options:NSDataWritingAtomic error:error]) return NO;
    }
    NSMutableSet *seenImages = [NSMutableSet set];
    for (id image in index[@"images"]) {
        if (![image isKindOfClass:NSDictionary.class] || ![image[@"name"] isKindOfClass:NSString.class] ||
            ![image[@"size"] isKindOfClass:NSNumber.class] || ![image[@"chunks"] isKindOfClass:NSDictionary.class]) {
            *error = Failure(@"NAND 索引无效"); return NO;
        }
        NSString *name = image[@"name"];
        if (![@[@"nand/cs0.pages", @"nand/cs1.pages", @"nand/cs2.pages", @"nand/cs3.pages"] containsObject:name] ||
            [seenImages containsObject:name]) { *error = Failure(@"NAND 芯片索引重复或无效"); return NO; }
        [seenImages addObject:name];
        uint64_t size = [image[@"size"] unsignedLongLongValue];
        if (size == 0 || size > (UINT64_C(1) << 34)) { *error = Failure(@"NAND 大小无效"); return NO; }
        NSURL *output = [destination URLByAppendingPathComponent:name];
        if (![fm createDirectoryAtURL:output.URLByDeletingLastPathComponent withIntermediateDirectories:YES attributes:nil error:error]) return NO;
        FILE *file = fopen(output.path.fileSystemRepresentation, "wb");
        if (!file) { *error = Failure(@"无法创建 NAND 文件"); return NO; }
        BOOL ok = ftruncate(fileno(file), (off_t)size) == 0;
        NSString *directory = name.stringByDeletingPathExtension;
        NSDictionary *chunks = image[@"chunks"];
        for (NSString *key in chunks) {
            @autoreleasepool {
                // Format-2 indices are six decimal digits. Unwritten ranges are
                // holes (zero XOR data); never allocate the logical 8GB in RAM.
                if (![key isKindOfClass:NSString.class] || key.length != 6 || [key rangeOfCharacterFromSet:
                    [[NSCharacterSet characterSetWithCharactersInString:@"0123456789"] invertedSet]].location != NSNotFound) {
                    ok = NO; break;
                }
                uint64_t offset = key.longLongValue * UINT64_C(1048576);
                if (!ok || offset >= size) { ok = NO; break; }
                NSURL *input = Component(source, [directory stringByAppendingPathComponent:[key stringByAppendingString:@".z"]], NO, error);
                NSDictionary *attributes = input ? [fm attributesOfItemAtPath:input.path error:error] : nil;
                if (!attributes || [attributes[NSFileSize] unsignedLongLongValue] > 2 * 1048576) { ok = NO; break; }
                NSData *compressed = [NSData dataWithContentsOfURL:input options:0 error:error];
                uLongf length = (uLongf)MIN(UINT64_C(1048576), size - offset);
                NSMutableData *plain = [NSMutableData dataWithLength:length];
                if (!compressed || uncompress(plain.mutableBytes, &length, compressed.bytes, compressed.length) != Z_OK ||
                    length != plain.length || ![Digest(plain) isEqual:chunks[key]] ||
                    fseeko(file, (off_t)offset, SEEK_SET) != 0 || fwrite(plain.bytes, 1, plain.length, file) != plain.length) {
                    ok = NO; break;
                }
            }
        }
        if (fflush(file) != 0 || fsync(fileno(file)) != 0) ok = NO;
        if (fclose(file) != 0) ok = NO;
        if (!ok) { if (!*error) *error = Failure(@"NAND 解压、摘要校验或写入失败"); return NO; }
    }
    if (seenImages.count != 4) { *error = Failure(@"NAND 芯片不完整"); return NO; }
    NSURL *bootrom = Component(source, @"bootrom.bin", NO, error);
    if (!bootrom || ![fm copyItemAtURL:bootrom toURL:[destination URLByAppendingPathComponent:@"bootrom.bin"] error:error]) return NO;
    // Carry preparation's typed security/storage settings, not arbitrary QEMU args.
    NSDictionary *machine = lock[@"machine"];
    if (![machine isKindOfClass:NSDictionary.class]) { *error = Failure(@"缺少设备准备参数"); return NO; }
    NSMutableDictionary *manifest = [@{@"format": @1, @"machine": @"iPod-Touch",
        @"name": [NSString stringWithFormat:@"iPod touch 2G — iOS %@", lock[@"product_version"] ?: @""],
        @"osVersion": lock[@"product_version"] ?: @"", @"files": @{@"bootrom": @"bootrom.bin",
        @"nor": @"nor.bin", @"nand": @"nand", @"iboot": @"iBoot.bin", @"gidBlobs": @"gid-blobs.bin"}} mutableCopy];
    if (machine[@"aes-uid"]) manifest[@"aesUID"] = machine[@"aes-uid"];
    if (machine[@"ecid"]) manifest[@"ecid"] = machine[@"ecid"];
    NSData *manifestData = [NSJSONSerialization dataWithJSONObject:manifest options:NSJSONWritingPrettyPrinted error:error];
    return manifestData && [manifestData writeToURL:[destination URLByAppendingPathComponent:@"firmware.json"] options:NSDataWritingAtomic error:error];
}
