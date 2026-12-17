// GPL-2.0-or-later. File-model admission for board-specific raw NAND stores.
// Geometry and file extents must match the exact QEMU device model; presence
// alone is not enough to admit a base image.
static BOOL NANDGeometryNumber(NSDictionary *geometry, NSString *key, uint64_t expected) {
    id value = geometry[key];
    return [value isKindOfClass:NSNumber.class] && [value unsignedLongLongValue] == expected;
}

static BOOL NANDGeometryString(NSDictionary *geometry, NSString *key, NSString *expected) {
    id value = geometry[key];
    return [value isKindOfClass:NSString.class] &&
        [[(NSString *)value lowercaseString] isEqual:[expected lowercaseString]];
}

static BOOL ValidateNANDStoreShape(NSURL *root, NSString *relative, NSString *board, NSError **error) {
    NSURL *nand = [root URLByAppendingPathComponent:relative isDirectory:YES];
    NSURL *geometryURL = [nand URLByAppendingPathComponent:@"geometry.json"];
    NSDictionary *attributes = [[NSFileManager defaultManager] attributesOfItemAtPath:geometryURL.path error:error];
    if (!attributes || [attributes[NSFileSize] unsignedLongLongValue] > 65536) {
        if (error && !*error) *error = Failure(@"NAND geometry.json 缺失或超出大小限制");
        return NO;
    }
    NSData *data = [NSData dataWithContentsOfURL:geometryURL options:0 error:error];
    id parsed = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:error] : nil;
    if (![parsed isKindOfClass:NSDictionary.class]) {
        if (error && !*error) *error = Failure(@"NAND geometry.json 不是有效对象");
        return NO;
    }
    NSDictionary *g = parsed;
    if ([board isEqual:@"n72ap"]) {
        uint64_t blocks=[g[@"blocks_per_ce"] unsignedLongLongValue];
        uint64_t chips=[g[@"chip_selects"] unsignedLongLongValue];
        uint64_t page=[g[@"page_bytes"] unsignedLongLongValue];
        uint64_t spare=[g[@"spare_bytes"] unsignedLongLongValue];
        uint64_t ppb=[g[@"pages_per_block"] unsignedLongLongValue];
        NSString *layout=g[@"layout"], *format=g[@"storage_format"], *blank=g[@"blank"];
        if (![g[@"board"] isEqual:@"n72ap"] || blocks!=4096 || chips!=4 || page!=4096 || spare!=64 || ppb!=128 ||
            ![layout isEqual:@"n72-generated-v1"] || ![format isEqual:@"nand-xor-blank-v2"] || ![blank isEqual:@"n72-generated"]) {
            if(error)*error=Failure(@"n72 NAND 必须匹配 4×4096/128/4096+64 的 generated-v1 原始页面镜像");
            return NO;
        }
        uint64_t chipBytes=blocks*ppb*(page+spare);
        for(NSUInteger cs=0;cs<4;cs++) {
            NSString *name=[NSString stringWithFormat:@"cs%lu.pages",(unsigned long)cs];
            NSDictionary *attrs=[NSFileManager.defaultManager attributesOfItemAtPath:[nand URLByAppendingPathComponent:name].path error:error];
            if(!attrs || [attrs[NSFileSize] unsignedLongLongValue]!=chipBytes) {
                if(error && !*error)*error=Failure(@"n72 NAND 芯片页文件缺失或与几何不符");
                return NO;
            }
        }
        return YES;
    }
    uint64_t buses, cePerBus, blocks, pagesPerBlock, pageBytes, spareBytes, chipBytes;
    if ([board isEqual:@"n88ap"] || [board isEqual:@"n90ap"]) {
        buses = 2; cePerBus = 4; blocks = 4096; pagesPerBlock = 128; pageBytes = 4096; spareBytes = 128;
        chipBytes = blocks * pagesPerBlock * (pageBytes + spareBytes);
        if (!NANDGeometryNumber(g, @"buses", buses) || !NANDGeometryNumber(g, @"ce_per_bus", cePerBus) ||
            !NANDGeometryNumber(g, @"blocks_per_ce", blocks) || !NANDGeometryNumber(g, @"pages_per_block", pagesPerBlock) ||
            !NANDGeometryNumber(g, @"page_bytes", pageBytes) || !NANDGeometryNumber(g, @"spare_bytes", spareBytes) ||
            !NANDGeometryString(g, @"chip_id", @"0xb614d5ad") ||
            ![g[@"storage_format"] isEqual:@"nand-xor-ff-v2"] || ![g[@"layout"] isEqual:@"generated"]) {
            if (error) *error = Failure(@"n88 geometry 必须匹配 K48 的 2×4、4096/128/4096+128、B614D5AD 镜像格式");
            return NO;
        }
    } else if ([board isEqual:@"n42ap"]) {
        buses = 2; cePerBus = 1; blocks = 2128; pagesPerBlock = 256; pageBytes = 16384; spareBytes = 64;
        chipBytes = blocks * pagesPerBlock * (pageBytes + spareBytes);
        if (!NANDGeometryNumber(g, @"buses", buses) || !NANDGeometryNumber(g, @"ce_per_bus", cePerBus) ||
            !NANDGeometryNumber(g, @"blocks_per_ce", blocks) || !NANDGeometryNumber(g, @"pages_per_block", pagesPerBlock) ||
            !NANDGeometryNumber(g, @"page_bytes", pageBytes) || !NANDGeometryNumber(g, @"spare_bytes", spareBytes) ||
            !NANDGeometryString(g, @"chip_id", @"0x014e5050") ||
            ![g[@"storage_format"] isEqual:@"nand-xor-ff-v2"] || ![g[@"layout"] isEqual:@"ppn-factory"]) {
            if (error) *error = Failure(@"n42 geometry 必须匹配 A6 PPN 的 2×1、2128/256/16384+64、014E5050 工厂镜像");
            return NO;
        }
    } else return YES;

    for (NSUInteger bus = 0; bus < buses; bus++) for (NSUInteger ce = 0; ce < cePerBus; ce++) {
        NSString *name = [NSString stringWithFormat:@"bus%lu-ce%lu.pages", (unsigned long)bus, (unsigned long)ce];
        NSURL *pageURL = [nand URLByAppendingPathComponent:name];
        NSDictionary *pageAttributes = [[NSFileManager defaultManager] attributesOfItemAtPath:pageURL.path error:error];
        if (!pageAttributes || [pageAttributes[NSFileSize] unsignedLongLongValue] != chipBytes) {
            if (error && !*error) *error = Failure([board isEqual:@"n88ap"] ?
                @"n88 K48 NAND 页面文件缺失或长度与几何不符" : @"n42 PPN NAND 页面文件缺失或长度与几何不符");
            return NO;
        }
    }
    return YES;
}
