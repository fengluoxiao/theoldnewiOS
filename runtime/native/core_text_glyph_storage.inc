// Lower CoreText transport only. No UIKit view, layout or control code.
#import <objc/runtime.h>
#import <objc/message.h>
typedef struct {
    int64_t count;
    const uint16_t *glyphs;
    const double *advances;
    const uint32_t *props;
    const int64_t *indexes,*absorbed;
} ONCTGlyphSnapshot;
typedef struct {
    uint32_t opcode,reserved;
    int64_t index,other;
    double x,y;
    uint64_t result;
    ONCTGlyphSnapshot snapshot;
} ONCTGlyphMessage;
typedef int32_t (*ONCTGlyphCallback)(void *,uint32_t,ONCTGlyphMessage *);
typedef struct ONCTGlyphFrame {
    ONCTGlyphCallback callback;void *context;BOOL failed;
} ONCTGlyphFrame;
_Static_assert(sizeof(ONCTGlyphSnapshot)==48,"native glyph snapshot ABI");
_Static_assert(sizeof(ONCTGlyphMessage)==96,"native glyph callback ABI");
_Static_assert(sizeof(CGFloat)==8&&sizeof(CFIndex)==8,"native CoreText widths");
static _Thread_local ONCTGlyphFrame *ONCTActiveGlyphFrame;
static char ONCTGlyphPayloadKey;
@interface ONCTGlyphPayload:NSObject
@property(nonatomic)uint32_t guest;
@property(nonatomic,strong)NSMutableArray *arrays;
@end
@implementation ONCTGlyphPayload
@end
@interface NSObject(OldNewCTGlyphPrivate)
- (instancetype)initWithInterface:(id)interface;
- (void)sync;
@end
static BOOL ONCTGlyphSend(id object,ONCTGlyphMessage *message) {
    ONCTGlyphPayload *payload=objc_getAssociatedObject(object,&ONCTGlyphPayloadKey);
    ONCTGlyphFrame *frame=ONCTActiveGlyphFrame;
    if(!payload)return NO;
    if(!frame) {
        NSLog(@"OldNewiOS CoreText glyph callback arrived outside an active guest transport");return NO;
    }
    if(frame->failed)return NO;
    if(!frame->callback(frame->context,payload.guest,message)){frame->failed=YES;return NO;}
    return YES;
}
static BOOL ONCTGlyphSetField(id object,const char *name,const void *value,size_t size) {
    Ivar field=class_getInstanceVariable(object_getClass(object),name);
    if(!field)return NO;
    NSUInteger actual=0;NSGetSizeAndAlignment(ivar_getTypeEncoding(field),&actual,NULL);
    if(actual!=size)return NO;
    memcpy((char *)(__bridge void *)object+ivar_getOffset(field),value,size);return YES;
}
static BOOL ONCTGlyphRefresh(id object) {
    ONCTGlyphMessage message={0};
    if(!ONCTGlyphSend(object,&message)||message.snapshot.count<0)return NO;
    ONCTGlyphSnapshot s=message.snapshot;
    if((uint64_t)s.count>SIZE_MAX/(2*sizeof(double)))return NO;
    const void *sources[]={s.glyphs,s.advances,s.props,s.indexes,s.absorbed};
    const size_t strides[]={sizeof(uint16_t),2*sizeof(double),sizeof(uint32_t),sizeof(int64_t),sizeof(int64_t)};
    const char *names[]={"_glyphs","_advances","_props","_stringIndexes","_absorbedCounts"};
    // Reject an incompatible native layout before changing any live pointer.
    const char *fields[]={"_glyphCount","_glyphs","_advances","_props","_stringIndexes","_absorbedCounts"};
    for(unsigned i=0;i<6;i++) {
        Ivar field=class_getInstanceVariable(object_getClass(object),fields[i]);
        NSUInteger size=0;
        if(!field)return NO;
        NSGetSizeAndAlignment(ivar_getTypeEncoding(field),&size,NULL);
        if(size!=8)return NO;
    }
    Ivar originsField=class_getInstanceVariable(object_getClass(object),"_origins");
    if(originsField) {
        NSUInteger size=0;NSGetSizeAndAlignment(ivar_getTypeEncoding(originsField),&size,NULL);
        if(size!=sizeof(void *))return NO;
    }
    NSMutableArray *arrays=[NSMutableArray new];
    for(unsigned i=0;i<5;i++) {
        NSMutableData *data=sources[i]?[NSMutableData dataWithBytes:sources[i] length:(size_t)s.count*strides[i]]:nil;
        [arrays addObject:data?:NSNull.null];
    }
    // Set every pointer before releasing the old snapshot. The original
    // interface owns guest arrays; native CoreText sees a converted copy.
    if(!ONCTGlyphSetField(object,"_glyphCount",&s.count,sizeof(s.count)))return NO;
    for(unsigned i=0;i<5;i++) {
        id data=arrays[i];void *bytes=data==NSNull.null?NULL:[data mutableBytes];
        if(!ONCTGlyphSetField(object,names[i],&bytes,sizeof(bytes)))return NO;
    }
    const void *origins=NULL;
    if(class_getInstanceVariable(object_getClass(object),"_origins")&&
       !ONCTGlyphSetField(object,"_origins",&origins,sizeof(origins)))return NO;
    ONCTGlyphPayload *payload=objc_getAssociatedObject(object,&ONCTGlyphPayloadKey);
    payload.arrays=arrays;return YES;
}
static void ONCTGlyphMutate(id object,ONCTGlyphMessage *message) {
    if(!ONCTGlyphSend(object,message)||!ONCTGlyphRefresh(object)) {
        if(ONCTActiveGlyphFrame)ONCTActiveGlyphFrame->failed=YES;
    }
}
static void *ONCTGlyphCopy(id object,SEL command,CFRange range) {
    ONCTGlyphMessage m={.opcode=1,.index=range.location,.other=range.length};
    return ONCTGlyphSend(object,&m)?(void *)(uintptr_t)m.result:NULL;
}
static void ONCTGlyphCustom(id object,SEL command,CGSize *advance,CFIndex index) {
    if(!advance)return;
    ONCTGlyphMessage m={.opcode=2,.index=index,.x=advance->width,.y=advance->height};
    if(ONCTGlyphSend(object,&m))*advance=CGSizeMake(m.x,m.y);
}
static void ONCTGlyphID(id object,SEL command,CGGlyph value,CFIndex index) {
    ONCTGlyphMessage m={.opcode=3,.index=index,.other=value};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphAdvance(id object,SEL command,CGSize value,CFIndex index) {
    ONCTGlyphMessage m={.opcode=4,.index=index,.x=value.width,.y=value.height};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphProps(id object,SEL command,uint32_t value,CFIndex index) {
    ONCTGlyphMessage m={.opcode=5,.index=index,.result=value};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphAbsorbed(id object,SEL command,CFIndex value,CFIndex index) {
    ONCTGlyphMessage m={.opcode=6,.index=index,.other=value};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphIndex(id object,SEL command,CFIndex value,CFIndex index) {
    ONCTGlyphMessage m={.opcode=7,.index=index,.other=value};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphSwap(id object,SEL command,CFIndex index,CFIndex other) {
    ONCTGlyphMessage m={.opcode=8,.index=index,.other=other};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphMove(id object,SEL command,CFIndex index,CFRange range) {
    ONCTGlyphMessage m={.opcode=9,.index=index,.other=range.location,.result=(uint64_t)range.length};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphInsert(id object,SEL command,CFRange range) {
    ONCTGlyphMessage m={.opcode=10,.index=range.location,.other=range.length};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphStack(id object,SEL command,CFIndex capacity) {
    ONCTGlyphMessage m={.opcode=11,.index=capacity};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphPush(id object,SEL command,CFIndex index) {
    ONCTGlyphMessage m={.opcode=12,.index=index};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphPop(id object,SEL command,CFIndex index) {
    ONCTGlyphMessage m={.opcode=13,.index=index};ONCTGlyphMutate(object,&m);
}
static void ONCTGlyphDispose(id object,SEL command) {
    ONCTGlyphMessage m={.opcode=14};ONCTGlyphMutate(object,&m);
}
static Class ONCTGlyphProxyClass(void) {
    static Class proxy;static dispatch_once_t once;
    dispatch_once(&once,^{
        Class base=NSClassFromString(@"CTGlyphStorageInterface");
        if(!base)return;
        Class created=objc_allocateClassPair(base,"OldNewiOSCTGlyphInterfaceProxy",0);
        if(!created)return;
        const char *names[]={"createCopy:","getCustomAdvance:forIndex:","setGlyphID:forIndex:",
            "setAdvance:forIndex:","setProps:forIndex:","setAbsorbedCount:forIndex:","setStringIndex:forIndex:",
            "swapGlyph:withIndex:","moveGlyphsTo:from:","insertGlyphs:","initGlyphStack:","pushGlyph:","popGlyph:","disposeGlyphStack"};
        IMP imps[]={(IMP)ONCTGlyphCopy,(IMP)ONCTGlyphCustom,(IMP)ONCTGlyphID,(IMP)ONCTGlyphAdvance,
            (IMP)ONCTGlyphProps,(IMP)ONCTGlyphAbsorbed,(IMP)ONCTGlyphIndex,(IMP)ONCTGlyphSwap,
            (IMP)ONCTGlyphMove,(IMP)ONCTGlyphInsert,(IMP)ONCTGlyphStack,(IMP)ONCTGlyphPush,(IMP)ONCTGlyphPop,(IMP)ONCTGlyphDispose};
        for(unsigned i=0;i<14;i++) {
            SEL selector=sel_registerName(names[i]);Method method=class_getInstanceMethod(base,selector);
            if(!method||!class_addMethod(created,selector,imps[i],method_getTypeEncoding(method))) {
                objc_disposeClassPair(created);return;
            }
        }
        objc_registerClassPair(created);proxy=created;
    });return proxy;
}
uint64_t oldnewios_ct_glyph_call(uint32_t operation,uint64_t handle,uint32_t guest,
                               ONCTGlyphCallback callback,void *context) {
    @autoreleasepool {
        ONCTGlyphFrame frame={.callback=callback,.context=context},*previous=ONCTActiveGlyphFrame;
        ONCTActiveGlyphFrame=&frame;uint64_t result=0;
        @try {
            if(operation==0) {
                Class proxyClass=ONCTGlyphProxyClass(),storageClass=NSClassFromString(@"_CTMutableGlyphStorage");
                if(proxyClass&&storageClass) {
                    id proxy=[proxyClass new];ONCTGlyphPayload *payload=[ONCTGlyphPayload new];payload.guest=guest;
                    objc_setAssociatedObject(proxy,&ONCTGlyphPayloadKey,payload,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
                    if(ONCTGlyphRefresh(proxy)) {
                        id storage=[[storageClass alloc]initWithInterface:proxy];
                        if(storage&&!frame.failed) {
                            objc_setAssociatedObject(storage,&ONCTGlyphPayloadKey,proxy,OBJC_ASSOCIATION_RETAIN_NONATOMIC);
                            result=(uint64_t)(uintptr_t)CFBridgingRetain(storage);
                        }
                    }
                }
            }else if(operation==1) {
                id storage=(__bridge id)(void *)(uintptr_t)handle;
                id proxy=objc_getAssociatedObject(storage,&ONCTGlyphPayloadKey);
                if(proxy&&ONCTGlyphRefresh(proxy)){[storage sync];if(!frame.failed)result=1;}
            }else if(operation==2) {
                if(handle)CFRelease((CFTypeRef)(uintptr_t)handle);
                if(!frame.failed)result=1;
            }
        }@catch(NSException *exception) {
            NSLog(@"OldNewiOS CoreText glyph transport failed: %@",exception.name);
        }@finally {ONCTActiveGlyphFrame=previous;}
        return result;
    }
}
