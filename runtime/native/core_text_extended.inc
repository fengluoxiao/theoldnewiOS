/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
static NSString *ONCTStringFromUTF16(NSData *data) {
    if(![data isKindOfClass:NSData.class] || data.length%2)return nil;
    NSMutableData *buffer=[NSMutableData dataWithLength:data.length];
    const uint8_t *bytes=data.bytes;unichar *units=buffer.mutableBytes;
    for(NSUInteger i=0;i<data.length/2;i++)units[i]=(unichar)(bytes[i*2]|bytes[i*2+1]<<8);
    return [[NSString alloc]initWithCharacters:units length:data.length/2];
}
int64_t oldnewios_ct_ligature(uint64_t font,uint16_t glyph,uint32_t capacity,float *out) {
    if(!font)return 0;
    @autoreleasepool {
        NSMutableData *buffer=out?[NSMutableData dataWithLength:(size_t)capacity*sizeof(CGFloat)]:nil;
        CGFloat *values=buffer.mutableBytes;
        CFIndex total=CTFontGetLigatureCaretPositions((CTFontRef)(uintptr_t)font,glyph,values,capacity);
        if(out)for(CFIndex i=0;i<MIN(total,(CFIndex)capacity);i++)out[i]=values[i];
        return total;
    }
}
void *oldnewios_ct_font_path(uint64_t font,uint16_t glyph,const float *matrix,uint32_t zero,uint32_t *length) {
    *length=0;if(!font)return NULL;
    if(matrix)for(int i=0;i<6;i++)if(!isfinite(matrix[i]))return NULL;
    @autoreleasepool {
        CGAffineTransform transform=ONCTMatrix(matrix);
        CGPathRef path=CTFontCreatePathForGlyph((CTFontRef)(uintptr_t)font,glyph,matrix?&transform:NULL);
        if(!path)return NULL;
        // The transport's explicit zero-point face keeps glyph identity while
        // its outline collapses to the transformed font origin.
        CGAffineTransform m=CTFontGetMatrix((CTFontRef)(uintptr_t)font);
        CGPoint origin=CGPointMake(m.tx,m.ty);if(matrix)origin=CGPointApplyAffineTransform(origin,transform);
        NSMutableArray *values=[NSMutableArray new];
        CGPathApplyWithBlock(path,^(const CGPathElement *element){
            [values addObject:@(element->type)];
            NSUInteger count=element->type==kCGPathElementMoveToPoint||element->type==kCGPathElementAddLineToPoint?1:
                element->type==kCGPathElementAddQuadCurveToPoint?2:element->type==kCGPathElementAddCurveToPoint?3:0;
            for(NSUInteger i=0;i<count;i++) {
                CGPoint p=zero?origin:element->points[i];[values addObject:@(p.x)];[values addObject:@(p.y)];
            }
        });CGPathRelease(path);
        NSData *data=[NSPropertyListSerialization dataWithPropertyList:values format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
        if(!data || data.length>UINT32_MAX)return NULL;void *bytes=malloc(data.length);if(!bytes)return NULL;
        memcpy(bytes,data.bytes,data.length);*length=(uint32_t)data.length;return bytes;
    }
}
