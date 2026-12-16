// Bottom-level CoreText operations used by the original UIFoundation.
// Every object here is a real native CoreText run/line/storage, not a view.
#include <dlfcn.h>
static NSMutableArray *ONCTPrivateRuns(const uint64_t *handles,uint32_t count) {
    if(count&&!handles)return nil;
    NSMutableArray *runs=[[NSMutableArray alloc]initWithCapacity:count];
    for(uint32_t i=0;i<count;i++) {
        CFTypeRef run=(CFTypeRef)(uintptr_t)handles[i];
        if(!run||CFGetTypeID(run)!=CTRunGetTypeID())return nil;
        [runs addObject:(__bridge id)run];
    }
    return runs;
}
// The old CFIndex/CGFloat/CFOptionFlags are converted by the Rust boundary;
// the function pointers below use the native widths throughout.
uint64_t oldnewios_ct_private_layout(uint32_t operation,uint64_t handle,
    const uint64_t *handles,uint32_t count,int32_t location,int32_t length,
    double a,double b,uint64_t flags,double *out) {
    @try {
        if(operation==0) {
            typedef CTLineRef(*Create)(CFArrayRef);
            Create create=(Create)dlsym(RTLD_DEFAULT,"CTLineCreateWithRunArray");
            NSMutableArray *runs=ONCTPrivateRuns(handles,count);
            if(!create||!runs)return 0;
            CTLineRef line=create((__bridge CFArrayRef)runs);
            return (uint64_t)(uintptr_t)line;
        }
        if(!handle)return 0;
        if(operation==1) {
            typedef id(*Get)(CTRunRef,CFRange *);
            Get get=(Get)dlsym(RTLD_DEFAULT,"CTRunGetGlyphStorage");if(!get||!out)return 0;
            CFRange range={0};id storage=get((CTRunRef)(uintptr_t)handle,&range);
            out[0]=range.location;out[1]=range.length;
            return storage?(uint64_t)(uintptr_t)CFBridgingRetain(storage):0;
        }
        if(operation==2||operation==3) {
            typedef void(*Sync)(CFTypeRef);
            Sync sync=(Sync)dlsym(RTLD_DEFAULT,operation==2?"CTRunSyncWithStorage":"CTLineSyncWithRuns");
            if(!sync)return 0;
            sync((CFTypeRef)(uintptr_t)handle);return 1;
        }
        if(operation==4) {
            typedef CGSize(*Advance)(CTRunRef);
            Advance get=(Advance)dlsym(RTLD_DEFAULT,"CTRunGetInitialAdvance");if(!get||!out)return 0;
            CGSize value=get((CTRunRef)(uintptr_t)handle);out[0]=value.width;out[1]=value.height;return 1;
        }
        if(operation==5) {
            typedef CTLineRef(*Create)(CTLineRef,CFRange,double);
            Create create=(Create)dlsym(RTLD_DEFAULT,"CTLineCreateFromLineWithOffset");
            if(!create||location<0||length<0||!isfinite(a))return 0;
            return (uint64_t)(uintptr_t)create((CTLineRef)(uintptr_t)handle,CFRangeMake(location,length),a);
        }
        if(operation==6) {
            typedef CTLineRef(*Create)(CTLineRef,CGFloat,double,CFOptionFlags);
            Create create=(Create)dlsym(RTLD_DEFAULT,"CTLineCreateJustifiedLineWithOptions");
            if(!create||!isfinite(a)||!isfinite(b))return 0;
            return (uint64_t)(uintptr_t)create((CTLineRef)(uintptr_t)handle,a,b,(CFOptionFlags)flags);
        }
        if(operation==7||operation==8) {
            typedef CFIndex(*Suggest)(CTLineRef,CFIndex,double,double);
            Suggest suggest=(Suggest)dlsym(RTLD_DEFAULT,operation==7?"CTLineSuggestLineBreakWithOffset":"CTLineSuggestClusterBreakWithOffset");
            if(!suggest||!out||location<0||!isfinite(a)||!isfinite(b))return 0;
            out[0]=suggest((CTLineRef)(uintptr_t)handle,location,a,b);return 1;
        }
    }@catch(NSException *exception) {
        NSLog(@"OldNewiOS private CoreText operation %u failed: %@",operation,exception.name);
    }
    return 0;
}
