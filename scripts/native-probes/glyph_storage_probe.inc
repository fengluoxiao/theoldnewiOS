// Included only in the dedicated native callback host, never a device IPA.
static void *ONCIGlyphPointer(id object,const char *name) {
    Ivar field=class_getInstanceVariable(object_getClass(object),name);void *value=NULL;
    if(field)memcpy(&value,(char *)(__bridge void *)object+ivar_getOffset(field),sizeof(value));return value;
}
static CFIndex ONCIGlyphCount(id object) {
    Ivar field=class_getInstanceVariable(object_getClass(object),"_count");CFIndex count=-1;
    if(field)memcpy(&count,(char *)(__bridge void *)object+ivar_getOffset(field),sizeof(count));return count;
}
uint32_t oldnewios_ci_glyph_storage(uint64_t handle,ONCTGlyphCallback callback,void *context) {
    ONCTGlyphFrame frame={.callback=callback,.context=context};ONCTGlyphPushFrame(&frame);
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
        if(frame.failed)flags=0;
    }@catch(NSException *exception) {NSLog(@"Native glyph fixture failed: %@",exception);flags=0;}
    @finally {ONCTGlyphPopFrame(&frame);}
    return flags;
}
