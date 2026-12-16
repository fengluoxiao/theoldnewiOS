// Included only in the dedicated native callback host, never a device IPA.
static void *ONCIGlyphPointer(id object,const char *name) {
    Ivar field=class_getInstanceVariable(object_getClass(object),name);void *value=NULL;
    if(field)memcpy(&value,(char *)(__bridge void *)object+ivar_getOffset(field),sizeof(value));return value;
}
static CFIndex ONCIGlyphCount(id object) {
    Ivar field=class_getInstanceVariable(object_getClass(object),"_count");CFIndex count=-1;
    if(field)memcpy(&count,(char *)(__bridge void *)object+ivar_getOffset(field),sizeof(count));return count;
}
uint32_t oldnewios_ci_glyph_storage(uint64_t handle) {
    ONCTGlyphFrame *frame=ONCTGlyphActiveFrame();if(!frame)return 0;
    uint32_t flags=0;
    @try {
        id storage=(__bridge id)(void *)(uintptr_t)handle;
        void *initial=ONCIGlyphPointer(storage,"_glyphs");
        ((void(*)(id,SEL,CGGlyph,CFIndex))objc_msgSend)(storage,sel_registerName("setGlyph:atIndex:"),0xfff0,1);
        ((void(*)(id,SEL,CGSize,CFIndex))objc_msgSend)(storage,sel_registerName("setAdvance:atIndex:"),CGSizeMake(1.25,2.5),1);
        ((void(*)(id,SEL,uint32_t,CFIndex))objc_msgSend)(storage,sel_registerName("setProps:atIndex:"),0xf1234567,1);
        ((void(*)(id,SEL,CFIndex,CFIndex))objc_msgSend)(storage,sel_registerName("setStringIndex:atIndex:"),70000,1);
        ((void(*)(id,SEL,CFIndex,CFIndex))objc_msgSend)(storage,sel_registerName("setAttachmentCount:atIndex:"),3,1);
        uint16_t *glyphs=ONCIGlyphPointer(storage,"_glyphs");CGSize *advances=ONCIGlyphPointer(storage,"_advances");
        uint32_t *props=ONCIGlyphPointer(storage,"_props");CFIndex *indexes=ONCIGlyphPointer(storage,"_stringIndices");
        if(glyphs==initial&&glyphs&&glyphs[1]==0xfff0)flags|=1;
        if(advances&&advances[1].width==1.25&&advances[1].height==2.5)flags|=2;
        if(props&&props[1]==0xf1234567)flags|=4;
        if(indexes&&indexes[1]==70000)flags|=8;
        CFIndex count=((CFIndex(*)(id,SEL,CFIndex))objc_msgSend)(storage,sel_registerName("attachmentCountAtIndex:"),1);
        if(count==3)flags|=16;
        ((void(*)(id,SEL,CFRange))objc_msgSend)(storage,sel_registerName("insertGlyphsAtRange:"),CFRangeMake(2,1));
        if(ONCIGlyphCount(storage)==4)flags|=32;
        void *copy=((void*(*)(id,SEL,CFRange))objc_msgSend)(storage,sel_registerName("copyWithRange:"),CFRangeMake(0,4));
        if(copy) {
            id copied=(__bridge id)copy;uint16_t *data=ONCIGlyphPointer(copied,"_glyphs");
            if(ONCIGlyphCount(copied)==4&&data&&data[1]==0xfff0)flags|=64;
            CFRelease(copy);
        }
        [storage sync];
        id proxy=objc_getAssociatedObject(storage,&ONCTGlyphPayloadKey);
        ONCTGlyphPayload *payload=objc_getAssociatedObject(proxy,&ONCTGlyphPayloadKey);payload.retiredArrays=nil;
        if(frame->failed)flags=0;
    }@catch(NSException *exception) {NSLog(@"Native glyph fixture failed: %@",exception);flags=0;}
    return flags;
}
uint32_t oldnewios_ci_mutable_callbacks(uint64_t handle) {
    ONCTTextContext *context=(__bridge ONCTTextContext *)(void *)(uintptr_t)handle;
    uint32_t flags=0;CFStringRef string=ONCTOriginalString(70000,3,(__bridge void *)context);
    if(string) {
        UniChar chars[3]={0};
        if(CFStringGetLength(string)==3) {
            CFStringGetCharacters(string,CFRangeMake(0,3),chars);
            if(chars[0]=='A'&&chars[1]==0xd83d&&chars[2]==0xde00)flags|=1;
        }
        CFRelease(string);
    }
    const uint8_t *first=ONCTOriginalBidi(70000,3,(__bridge void *)context);
    if(first&&first[0]==0&&first[1]==1&&first[2]==2)flags|=2;
    string=ONCTOriginalString(70000,3,(__bridge void *)context);if(string)CFRelease(string);
    const uint8_t *second=ONCTOriginalBidi(70000,3,(__bridge void *)context);
    if(first&&first==second&&first[2]==2)flags|=4;
    id font=CFBridgingRelease(CTFontCreateWithName(CFSTR("Helvetica"),16,NULL));
    NSAttributedString *text=[[NSAttributedString alloc]initWithString:@"A" attributes:@{(__bridge NSString *)kCTFontAttributeName:font}];
    CTLineRef line=CTLineCreateWithAttributedString((__bridge CFAttributedStringRef)text);
    CFArrayRef runs=CTLineGetGlyphRuns(line);
    CTRunRef run=CFArrayGetValueAtIndex(runs,0);
    CTRunRef copied=ONCTOriginalRunCopy(run,123,(__bridge void *)context);
    if(copied==run)flags|=8;
    if(copied&&CFGetTypeID(copied)==CTRunGetTypeID()&&CTRunGetGlyphCount(copied)==1)flags|=16;
    if(copied)CFRelease(copied);CFRelease(line);return flags;
}
