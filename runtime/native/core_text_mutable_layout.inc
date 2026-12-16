// Private CoreText constructors only. Callback contexts contain guest tokens,
// never Environment pointers. The guest faces own these explicit native +1s.
@interface ONCTTextContext:NSObject
@property(nonatomic)uint32_t guest;
@property(nonatomic,strong)NSMutableDictionary<NSString *,NSMutableData *> *bidiBuffers;
@end
@implementation ONCTTextContext
@end
uint64_t oldnewios_ct_text_context(uint32_t guest) {
    ONCTTextContext *context=[ONCTTextContext new];context.guest=guest;
    context.bidiBuffers=[NSMutableDictionary new];
    return (uint64_t)(uintptr_t)CFBridgingRetain(context);
}
uint64_t oldnewios_ct_copy_utf16(const uint16_t *chars,uint32_t count) {
    if(count&&!chars)return 0;
    return (uint64_t)(uintptr_t)CFStringCreateWithCharacters(NULL,chars,count);
}
static BOOL ONCTTextSend(ONCTTextContext *context,ONCTGlyphMessage *message) {
    ONCTGlyphFrame *frame=ONCTGlyphActiveFrame();
    if(!frame) {NSLog(@"OldNewiOS text callback arrived outside an active guest transport");return NO;}
    if(frame->failed)return NO;
    if(!frame->callback(frame->context,context.guest,message)){frame->failed=YES;return NO;}
    return YES;
}
static CFStringRef ONCTOriginalString(CFIndex start,CFIndex length,void *opaque) {
    ONCTTextContext *context=(__bridge ONCTTextContext *)opaque;
    ONCTGlyphMessage message={.opcode=20,.index=start,.other=length};
    return ONCTTextSend(context,&message)?(CFStringRef)(uintptr_t)message.result:NULL;
}
static const uint8_t *ONCTOriginalBidi(CFIndex start,CFIndex length,void *opaque) {
    if(length<0)return NULL;
    ONCTTextContext *context=(__bridge ONCTTextContext *)opaque;
    ONCTGlyphMessage message={.opcode=21,.index=start,.other=length};
    if(!ONCTTextSend(context,&message)||!message.result)return NULL;
    NSString *key=[[NSString alloc]initWithFormat:@"%lld:%lld",(long long)start,(long long)length];
    NSMutableData *buffer=context.bidiBuffers[key];
    if(!buffer) {
        buffer=[[NSMutableData alloc]initWithBytes:(const void *)(uintptr_t)message.result length:(NSUInteger)length];
        context.bidiBuffers[key]=buffer;
    }else if(length)memcpy(buffer.mutableBytes,(const void *)(uintptr_t)message.result,(size_t)length);
    return buffer.bytes;
}
static CTRunRef ONCTOriginalRunCopy(CTRunRef run,CFIndex index,void *opaque) {
    ONCTTextContext *context=(__bridge ONCTTextContext *)opaque;
    ONCTGlyphMessage message={.opcode=22,.index=index,.result=(uint64_t)(uintptr_t)run};
    return ONCTTextSend(context,&message)?(CTRunRef)(uintptr_t)message.result:NULL;
}
uint64_t oldnewios_ct_mutable_runs(uint64_t storage,int32_t location,int32_t length,
    const uint8_t *bytes,size_t size,uint32_t options,uint64_t callback_context,uint32_t has_bidi) {
    if(!storage||!callback_context||location<0||length<0)return 0;
    // No autoreleasepool may span a yielding original callback.
    @try {
        typedef CFTypeRef(*Create)(id,CFRange,CFDictionaryRef,CFOptionFlags,
            CFStringRef(*)(CFIndex,CFIndex,void *),const uint8_t *(*)(CFIndex,CFIndex,void *),void *);
        Create create=(Create)dlsym(RTLD_DEFAULT,"CTRunCreateMutableRunsWithStorageAndOptions");
        id attrs=ONCTDecode(ONCTReadTree(bytes,size),0,nil);
        if(!create||![attrs isKindOfClass:NSDictionary.class])return 0;
        CFTypeRef result=create((__bridge id)(void *)(uintptr_t)storage,CFRangeMake(location,length),
            (__bridge CFDictionaryRef)attrs,(CFOptionFlags)options,ONCTOriginalString,
            has_bidi?ONCTOriginalBidi:NULL,(void *)(uintptr_t)callback_context);
        ONCTGlyphFrame *frame=ONCTGlyphActiveFrame();
        if(result&&frame&&frame->failed){CFRelease(result);return 0;}
        return (uint64_t)(uintptr_t)result;
    }@catch(NSException *exception) {NSLog(@"OldNewiOS mutable run creation failed: %@",exception.name);return 0;}
}
uint64_t oldnewios_ct_typesetter_runs(const uint64_t *handles,uint32_t count,
    const uint16_t *chars,uint32_t length,uint64_t callback_context) {
    @try {
        typedef CTTypesetterRef(*Create)(CFArrayRef,CFStringRef,CTRunRef(*)(CTRunRef,CFIndex,void *),void *);
        Create create=(Create)dlsym(RTLD_DEFAULT,"CTTypesetterCreateWithRunArray");
        NSMutableArray *runs=ONCTPrivateRuns(handles,count);if(!create||!runs)return 0;
        id string=chars?CFBridgingRelease(CFStringCreateWithCharacters(NULL,chars,length)):nil;
        CTTypesetterRef result=create((__bridge CFArrayRef)runs,(__bridge CFStringRef)string,
            callback_context?ONCTOriginalRunCopy:NULL,(void *)(uintptr_t)callback_context);
        ONCTGlyphFrame *frame=ONCTGlyphActiveFrame();
        if(result&&frame&&frame->failed){CFRelease(result);return 0;}
        return (uint64_t)(uintptr_t)result;
    }@catch(NSException *exception) {NSLog(@"OldNewiOS run-array typesetter creation failed: %@",exception.name);return 0;}
}
uint64_t oldnewios_ct_mutable_result(uint64_t object,uint32_t index,uint32_t *count,uint32_t *kind) {
    if(!object||!count||!kind)return 0;
    CFTypeRef value=(CFTypeRef)(uintptr_t)object;CFTypeID type=CFGetTypeID(value);
    *count=0;*kind=0;
    if(type==CTRunGetTypeID()){*count=1;*kind=1;return 0;}
    if(type!=CFArrayGetTypeID())return 0;
    CFArrayRef array=(CFArrayRef)value;CFIndex length=CFArrayGetCount(array);
    if(length<0||(uint64_t)length>UINT32_MAX)return 0;
    *count=(uint32_t)length;*kind=2;
    if(index>=*count)return 0;
    CFTypeRef child=CFArrayGetValueAtIndex(array,index);
    return child&&CFGetTypeID(child)==CTRunGetTypeID()?(uint64_t)(uintptr_t)CFRetain(child):0;
}
