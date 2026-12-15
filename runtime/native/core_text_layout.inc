/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
// Included by core_text_fonts.m so all attributes use the same typed transport.
enum { ONCTLine=4, ONCTRun=5, ONCTTypesetter=6, ONCTFramesetter=7, ONCTFrame=8 };
static NSDictionary *ONCTReadTree(const uint8_t *bytes,size_t length) {
    if(!bytes)return nil;
    id tree=[NSPropertyListSerialization propertyListWithData:[NSData dataWithBytesNoCopy:(void *)bytes length:length freeWhenDone:NO]
        options:NSPropertyListImmutable format:NULL error:NULL];
    return [tree isKindOfClass:NSDictionary.class]?tree:nil;
}
static NSAttributedString *ONCTAttributed(NSDictionary *tree) {
    if(![tree[@"utf16"] isKindOfClass:NSData.class] || ![tree[@"runs"] isKindOfClass:NSArray.class])return nil;
    NSData *data=tree[@"utf16"];if(data.length%2)return nil;
    // Decode code units directly; UTF-8 conversion would change surrogate offsets.
    NSMutableData *units=[NSMutableData dataWithLength:data.length];
    const uint8_t *bytes=data.bytes;unichar *chars=units.mutableBytes;
    for(NSUInteger i=0;i<data.length/2;i++)chars[i]=(unichar)(bytes[i*2]|bytes[i*2+1]<<8);
    NSString *text=[[NSString alloc]initWithCharacters:chars length:data.length/2];
    NSMutableAttributedString *result=[[NSMutableAttributedString alloc]initWithString:text];
    NSUInteger cursor=0;
    for(NSDictionary *run in tree[@"runs"]) {
        NSUInteger start=[run[@"location"] unsignedIntegerValue],length=[run[@"length"] unsignedIntegerValue];
        if(start!=cursor || start>text.length || length>text.length-start || !length)return nil;
        id attributes=ONCTDecode(run[@"attributes"],0,nil);if(![attributes isKindOfClass:NSDictionary.class])return nil;
        [result setAttributes:attributes range:NSMakeRange(start,length)];cursor=start+length;
    }
    return cursor==text.length?[result copy]:nil;
}
static CGPathRef ONCTPath(NSArray *instructions) CF_RETURNS_RETAINED {
    if(![instructions isKindOfClass:NSArray.class])return NULL;
    CGMutablePathRef path=CGPathCreateMutable();NSUInteger cursor=0;
    while(cursor<instructions.count) {
        NSInteger op=[instructions[cursor++] integerValue];NSUInteger count=op==0||op==1?2:op==2?4:op==3?6:op==4?0:NSUIntegerMax;
        if(count==NSUIntegerMax || count>instructions.count-cursor){CGPathRelease(path);return NULL;}
        double v[6];for(NSUInteger i=0;i<count;i++){v[i]=[instructions[cursor++] doubleValue];if(!isfinite(v[i])){CGPathRelease(path);return NULL;}}
        switch(op) {
        case 0:CGPathMoveToPoint(path,NULL,v[0],v[1]);break;case 1:CGPathAddLineToPoint(path,NULL,v[0],v[1]);break;
        case 2:CGPathAddQuadCurveToPoint(path,NULL,v[0],v[1],v[2],v[3]);break;
        case 3:CGPathAddCurveToPoint(path,NULL,v[0],v[1],v[2],v[3],v[4],v[5]);break;
        case 4:CGPathCloseSubpath(path);break;
        }
    }
    return path;
}
uint64_t oldnewios_ct_layout_create(uint32_t op,uint64_t base,uint64_t secondary,const uint8_t *bytes,size_t size,
                                  int32_t location,int32_t length,double offset,double width,uint64_t flags) {
    if(location<0 || length<0 || !isfinite(offset) || !isfinite(width))return 0;
    @autoreleasepool {@try {
        NSDictionary *tree=ONCTReadTree(bytes,size);CFTypeRef result=NULL;
        CFRange range=CFRangeMake(location,length);
        if(op==1 || op==2 || op==6) {
            NSAttributedString *text=ONCTAttributed(tree[@"attributed"]?:tree);if(!text)return 0;
            if(op==1)result=CTLineCreateWithAttributedString((__bridge CFAttributedStringRef)text);
            if(op==2) {
                id options=tree[@"options"]?ONCTDecode(tree[@"options"],0,nil):nil;
                if(options && ![options isKindOfClass:NSDictionary.class])return 0;
                result=CTTypesetterCreateWithAttributedStringAndOptions((__bridge CFAttributedStringRef)text,(__bridge CFDictionaryRef)options);
            }
            if(op==6)result=CTFramesetterCreateWithAttributedString((__bridge CFAttributedStringRef)text);
        }else if(op==3 && base)result=CTTypesetterCreateLineWithOffset((CTTypesetterRef)(uintptr_t)base,range,offset);
        else if(op==4 && base && flags<=2)result=CTLineCreateTruncatedLine((CTLineRef)(uintptr_t)base,width,(CTLineTruncationType)flags,(CTLineRef)(uintptr_t)secondary);
        else if(op==5 && base)result=CTLineCreateJustifiedLine((CTLineRef)(uintptr_t)base,offset,width);
        else if(op==7 && base) {
            CGPathRef path=ONCTPath(tree[@"path"]);if(!path)return 0;
            id attributes=tree[@"attributes"]?ONCTDecode(tree[@"attributes"],0,nil):nil;
            if(!tree[@"attributes"] || [attributes isKindOfClass:NSDictionary.class])
                result=CTFramesetterCreateFrame((CTFramesetterRef)(uintptr_t)base,range,path,(__bridge CFDictionaryRef)attributes);
            CGPathRelease(path);
        }
        return (uint64_t)(uintptr_t)result;
    }@catch(NSException *e){NSLog(@"[CORETEXT] layout create %u: %@",op,e.reason);return 0;}}
}
static BOOL ONCTRange(CFIndex total,int32_t location,int32_t length,CFRange *out) {
    if(location<0 || length<0 || location>total)return NO;
    CFIndex count=length?length:total-location;if(count>total-location)return NO;
    *out=CFRangeMake(location,count);return YES;
}
static void ONCTRect(CGRect rect,double *out) {out[0]=rect.origin.x;out[1]=rect.origin.y;out[2]=rect.size.width;out[3]=rect.size.height;}
double oldnewios_ct_layout_query(uint64_t object,uint32_t kind,uint32_t op,int32_t location,int32_t length,
                                double a,double b,uint64_t flags,double *out) {
    if(!object || !out)return NAN;
    @autoreleasepool {@try {
        CFRange range=CFRangeMake(location,length);CGFloat ascent=0,descent=0,leading=0;double width=0;
        if(kind==ONCTLine) {
            CTLineRef line=(CTLineRef)(uintptr_t)object;
            switch(op) {
            case 0:width=CTLineGetTypographicBounds(line,&ascent,&descent,&leading);out[0]=ascent;out[1]=descent;out[2]=leading;return width;
            case 1:return CTLineGetGlyphCount(line);
            case 2:range=CTLineGetStringRange(line);out[0]=range.location;out[1]=range.length;return 0;
            case 3:ONCTRect(CTLineGetBoundsWithOptions(line,(CTLineBoundsOptions)flags),out);return 0;
            case 4:return CTLineGetTrailingWhitespaceWidth(line);
            case 5:return CTLineGetPenOffsetForFlush(line,a,b);
            case 6:{CFIndex index=CTLineGetStringIndexForPosition(line,CGPointMake(a,b));return index==kCFNotFound?-1:index;}
            case 7:{CGFloat secondary=0;CGFloat result=CTLineGetOffsetForStringIndex(line,location,&secondary);out[0]=secondary;return result;}
            case 8:return CFArrayGetCount(CTLineGetGlyphRuns(line));
            case 14:ONCTRect(CTLineGetImageBounds(line,NULL),out);return 0;
            }
        }else if(kind==ONCTRun) {
            CTRunRef run=(CTRunRef)(uintptr_t)object;
            if((op==0 || op==14) && !ONCTRange(CTRunGetGlyphCount(run),location,length,&range))return NAN;
            switch(op) {
            case 0:width=CTRunGetTypographicBounds(run,range,&ascent,&descent,&leading);out[0]=ascent;out[1]=descent;out[2]=leading;return width;
            case 1:return CTRunGetGlyphCount(run);
            case 2:range=CTRunGetStringRange(run);out[0]=range.location;out[1]=range.length;return 0;
            case 9:return CTRunGetStatus(run);
            case 10:{CGAffineTransform m=CTRunGetTextMatrix(run);out[0]=m.a;out[1]=m.b;out[2]=m.c;out[3]=m.d;out[4]=m.tx;out[5]=m.ty;return 0;}
            case 14:ONCTRect(CTRunGetImageBounds(run,NULL,range),out);return 0;
            }
        }else if(kind==ONCTTypesetter && location>=0) {
            if(op==11)return CTTypesetterSuggestLineBreakWithOffset((CTTypesetterRef)(uintptr_t)object,location,a,b);
            if(op==12)return CTTypesetterSuggestClusterBreakWithOffset((CTTypesetterRef)(uintptr_t)object,location,a,b);
        }else if(kind==ONCTFrame) {
            CTFrameRef frame=(CTFrameRef)(uintptr_t)object;
            if(op==8)return CFArrayGetCount(CTFrameGetLines(frame));
            if(op==2 || op==13){range=op==2?CTFrameGetStringRange(frame):CTFrameGetVisibleStringRange(frame);out[0]=range.location;out[1]=range.length;return 0;}
        }
        return NAN;
    }@catch(NSException *e){NSLog(@"[CORETEXT] layout query %u: %@",op,e.reason);return NAN;}}
}
uint64_t oldnewios_ct_layout_child(uint64_t object,uint32_t kind,uint32_t index) {
    if(!object)return 0;
    CFTypeRef result=NULL;CFArrayRef array=NULL;
    if(kind==ONCTLine)array=CTLineGetGlyphRuns((CTLineRef)(uintptr_t)object);
    else if(kind==ONCTFrame)array=CTFrameGetLines((CTFrameRef)(uintptr_t)object);
    else if(kind==ONCTFramesetter && index==0)result=CTFramesetterGetTypesetter((CTFramesetterRef)(uintptr_t)object);
    if(array && index<CFArrayGetCount(array))result=CFArrayGetValueAtIndex(array,index);
    return result?(uint64_t)(uintptr_t)CFRetain(result):0;
}
uint32_t oldnewios_ct_layout_data(uint64_t object,uint32_t kind,uint32_t op,int32_t location,int32_t length,double *out,uint32_t capacity) {
    if(!object)return UINT32_MAX;
    @autoreleasepool {@try {
        CFRange range;CFIndex total=kind==ONCTRun?CTRunGetGlyphCount((CTRunRef)(uintptr_t)object):
            kind==ONCTFrame?CFArrayGetCount(CTFrameGetLines((CTFrameRef)(uintptr_t)object)):-1;
        if(!ONCTRange(total,location,length,&range))return UINT32_MAX;
        NSUInteger stride=op==1||op==2||op==4?2:1;
        if((uint64_t)range.length*stride>=UINT32_MAX)return UINT32_MAX;
        uint32_t count=(uint32_t)(range.length*stride);if(!out)return count;
        if(capacity<count)return UINT32_MAX;if(!range.length)return 0;
        if(kind==ONCTRun && op==0) {
            NSMutableData *data=[NSMutableData dataWithLength:range.length*sizeof(CGGlyph)];CGGlyph *v=data.mutableBytes;
            CTRunGetGlyphs((CTRunRef)(uintptr_t)object,range,v);for(CFIndex i=0;i<range.length;i++)out[i]=v[i];
        }else if(kind==ONCTRun && op==1) {
            NSMutableData *data=[NSMutableData dataWithLength:range.length*sizeof(CGPoint)];CGPoint *v=data.mutableBytes;
            CTRunGetPositions((CTRunRef)(uintptr_t)object,range,v);for(CFIndex i=0;i<range.length;i++){out[i*2]=v[i].x;out[i*2+1]=v[i].y;}
        }else if(kind==ONCTRun && op==2) {
            NSMutableData *data=[NSMutableData dataWithLength:range.length*sizeof(CGSize)];CGSize *v=data.mutableBytes;
            CTRunGetAdvances((CTRunRef)(uintptr_t)object,range,v);for(CFIndex i=0;i<range.length;i++){out[i*2]=v[i].width;out[i*2+1]=v[i].height;}
        }else if(kind==ONCTRun && op==3) {
            NSMutableData *data=[NSMutableData dataWithLength:range.length*sizeof(CFIndex)];CFIndex *v=data.mutableBytes;
            CTRunGetStringIndices((CTRunRef)(uintptr_t)object,range,v);for(CFIndex i=0;i<range.length;i++)out[i]=v[i];
        }else if(kind==ONCTFrame && op==4) {
            NSMutableData *data=[NSMutableData dataWithLength:range.length*sizeof(CGPoint)];CGPoint *v=data.mutableBytes;
            CTFrameGetLineOrigins((CTFrameRef)(uintptr_t)object,range,v);for(CFIndex i=0;i<range.length;i++){out[i*2]=v[i].x;out[i*2+1]=v[i].y;}
        }else return UINT32_MAX;
        return count;
    }@catch(NSException *e){NSLog(@"[CORETEXT] layout data %u: %@",op,e.reason);return UINT32_MAX;}}
}
void *oldnewios_ct_layout_attributes(uint64_t object,uint32_t *length) {
    *length=0;if(!object)return NULL;
    @autoreleasepool {@try {
        id tree=ONCTEncode((__bridge id)CTRunGetAttributes((CTRunRef)(uintptr_t)object),0,nil);if(!tree)return NULL;
        NSData *data=[NSPropertyListSerialization dataWithPropertyList:tree format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
        if(!data || data.length>UINT32_MAX)return NULL;
        void *bytes=malloc(data.length);if(!bytes)return NULL;memcpy(bytes,data.bytes,data.length);*length=(uint32_t)data.length;return bytes;
    }@catch(NSException *e){NSLog(@"[CORETEXT] run attributes: %@",e.reason);return NULL;}}
}
int oldnewios_ct_frame_size(uint64_t base,int32_t location,int32_t length,const uint8_t *bytes,size_t size,float width,float height,double *out) {
    if(!base || !out || location<0 || length<0 || width<0 || height<0 || isnan(width) || isnan(height))return 0;
    @autoreleasepool {@try {
        id attrs=bytes?ONCTDecode(ONCTReadTree(bytes,size),0,nil):nil;
        if(bytes && ![attrs isKindOfClass:NSDictionary.class])return 0;
        CFRange fit;CGSize result=CTFramesetterSuggestFrameSizeWithConstraints((CTFramesetterRef)(uintptr_t)base,
            CFRangeMake(location,length),(__bridge CFDictionaryRef)attrs,CGSizeMake(width,height),&fit);
        out[0]=result.width;out[1]=result.height;out[2]=fit.location;out[3]=fit.length;return 1;
    }@catch(NSException *e){NSLog(@"[CORETEXT] frame sizing: %@",e.reason);return 0;}}
}
static BOOL ONCTLayoutDraw(uint64_t object,uint32_t kind,uint32_t operation,int32_t location,int32_t length,CGContextRef context,float *bounds) {
    CFRange range=CFRangeMake(location,length);
    if(kind==ONCTRun && !ONCTRange(CTRunGetGlyphCount((CTRunRef)(uintptr_t)object),location,length,&range))return NO;
    if(operation==4 && kind==ONCTLine)CTLineDraw((CTLineRef)(uintptr_t)object,context);
    else if(operation==5 && kind==ONCTRun)CTRunDraw((CTRunRef)(uintptr_t)object,context,range);
    else if(operation==7 && kind==ONCTFrame)CTFrameDraw((CTFrameRef)(uintptr_t)object,context);
    else if(operation==6 && (kind==ONCTLine || kind==ONCTRun)) {
        CGRect rect=kind==ONCTLine?CTLineGetImageBounds((CTLineRef)(uintptr_t)object,context):CTRunGetImageBounds((CTRunRef)(uintptr_t)object,context,range);
        bounds[0]=rect.origin.x;bounds[1]=rect.origin.y;bounds[2]=rect.size.width;bounds[3]=rect.size.height;
    }else return NO;
    return YES;
}
