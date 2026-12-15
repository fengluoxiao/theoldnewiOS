/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
// Compile this host tool for iOS 27, never macOS. It reads runtime metadata;
// it does not instantiate old UIKit, render an application, or call private APIs.
#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>
#import <QuartzCore/QuartzCore.h>
#import <UIKit/UIKit.h>
#import <TargetConditionals.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>

static NSArray *Methods(Class cls) {
    unsigned int count=0;Method *methods=class_copyMethodList(cls,&count);
    NSMutableArray *result=[NSMutableArray new];
    for(unsigned int i=0;i<count;i++) {
        const char *name=sel_getName(method_getName(methods[i]));
        const char *encoding=method_getTypeEncoding(methods[i]);
        [result addObject:@{@"selector":name?@(name):@"",@"encoding":encoding?@(encoding):@""}];
    }
    free(methods);
    return [result sortedArrayUsingComparator:^NSComparisonResult(NSDictionary *a,NSDictionary *b){
        return [a[@"selector"] compare:b[@"selector"]];
    }];
}
int main(void) {
    @autoreleasepool {
        NSString *version=UIDevice.currentDevice.systemVersion;
        if(!TARGET_OS_SIMULATOR || ![version hasPrefix:@"27."]) {
            fprintf(stderr,"An actual iOS 27 simulator runtime is required\n");return 2;
        }
        NSMutableArray *images=[NSMutableArray new];
        NSMutableArray *handles=[NSMutableArray new];
        for(NSString *name in @[@"FrontBoardServices",@"BackBoardServices",@"GraphicsServices",@"BaseBoard"]) {
            NSString *path=[NSString stringWithFormat:@"/System/Library/PrivateFrameworks/%@.framework/%@",name,name];
            void *image=dlopen(path.UTF8String,RTLD_LAZY|RTLD_LOCAL);
            if(image)[handles addObject:[NSValue valueWithPointer:image]];
            [images addObject:@{@"image":path,@"available":@(image!=NULL)}];
            // Keep successful loads alive while inspecting their classes.
        }
        NSArray *names=@[@"_CTGlyphStorage",@"_CTMutableGlyphStorage",@"_CTNativeGlyphStorage",@"CTGlyphStorageInterface",
            @"NSISEngine",@"NSISVariable",@"NSISLinearExpression",@"NSISConstraint",@"NSLayoutConstraint",
            @"CAContext",@"CADisplay",@"CALayer",@"CAAnimation",@"CATransaction",
            @"FBSWorkspace",@"FBSUIApplicationWorkspace",@"FBSSerialQueue",@"FBSDisplay",@"FBSScene",
            @"FBSSceneSettings",@"FBSMutableSceneSettings",@"FBSSceneClientSettings",@"FBSMutableSceneClientSettings",
            @"FBSSceneTransitionContext",@"FBSSceneSettingsDiffInspector",@"FBSSceneClientSettingsDiffInspector",
            @"FBSSystemService",@"FBSUIApplicationSystemService",@"BSSettings",@"BSMutableSettings",
            @"BSAction",@"BSAnimationSettings",@"BKSSystemService",@"BKSEventFocusManager",@"BKSProcessAssertion"];
        NSMutableArray *classes=[NSMutableArray new];
        for(NSString *name in names) {
            Class cls=NSClassFromString(name);
            NSMutableDictionary *entry=[@{@"name":name,@"available":@(cls!=Nil)}mutableCopy];
            if(cls) {
                Class parent=class_getSuperclass(cls);const char *image=class_getImageName(cls);
                entry[@"superclass"]=parent?@(class_getName(parent)):(id)NSNull.null;
                entry[@"image"]=image?@(image):(id)NSNull.null;
                entry[@"instance_methods"]=Methods(cls);entry[@"class_methods"]=Methods(object_getClass(cls));
            }
            [classes addObject:entry];
        }
        NSArray *functions=@[@"CTGlyphStorageCreateMutableWithInterface",@"CTGlyphStorageGetRefCon",@"CTGlyphStorageSyncWithInterface",
            @"CTRunCreateMutableRunsWithStorageAndOptions",@"CTRunGetGlyphStorage",@"CTRunSyncWithStorage",@"CTRunGetInitialAdvance",
            @"CTTypesetterCreateWithRunArray",@"CTLineCreateWithRunArray",@"CTLineCreateFromLineWithOffset",
            @"CTLineCreateJustifiedLineWithOptions",@"CTLineSyncWithRuns",@"CTLineSuggestClusterBreakWithOffset",@"CTLineSuggestLineBreakWithOffset",
            @"CTFontCreateForCharactersWithLanguage",@"CTFontGetTransformedAdvancesForGlyphsAndStyle",@"CTFontTransformGlyphs",
            @"CTFontDrawGlyphsAtPositions",@"CTFontDrawGlyphsWithAdvances",@"CTFontDescriptorIsSystemUIFont",
            @"CTFontCreateWithNameAndOptions",@"CTFontDescriptorCreateWithAttributesAndOptions",
            @"BKSDisplayServicesStart",@"BKSDisplayServicesGetMainScreenInfo",@"GSEventInitialize",@"GSEventRegisterEventCallBack",
            @"GSEventRun",@"GSEventRunModal",@"GSEventPushRunLoopMode",@"GSEventPopRunLoopMode",
            @"_CFRuntimeRegisterClass",@"_CFRuntimeGetClassWithTypeID",@"_CFRuntimeCreateInstance",@"_CFRuntimeBridgeClasses"];
        NSMutableArray *symbols=[NSMutableArray new];
        for(NSString *name in functions) {
            void *address=dlsym(RTLD_DEFAULT,name.UTF8String);Dl_info info={0};
            NSString *scope=@"RTLD_DEFAULT";
            if(!address)for(NSValue *handle in handles) {
                address=dlsym(handle.pointerValue,name.UTF8String);
                if(address){scope=@"explicit framework handle";break;}
            }
            NSMutableDictionary *entry=[@{@"name":name,@"available":@(address!=NULL)}mutableCopy];
            if(address)entry[@"lookup_scope"]=scope;
            if(address && dladdr(address,&info) && info.dli_fname)entry[@"image"]=@(info.dli_fname);
            // No address or guessed C signature is exported as a contract.
            [symbols addObject:entry];
        }
        NSDictionary *report=@{@"evidence":@"Native iOS27 class/method/export availability only; no old application or compatibility pass.",
            @"system_version":version,@"simulator":@(TARGET_OS_SIMULATOR),@"pointer_bytes":@(sizeof(void *)),
            @"cgfloat_bytes":@(sizeof(CGFloat)),@"coretext_type_id":@(CTFontGetTypeID()),@"images":images,@"classes":classes,@"symbols":symbols};
        NSError *error=nil;NSData *json=[NSJSONSerialization dataWithJSONObject:report options:NSJSONWritingSortedKeys error:&error];
        if(!json){fprintf(stderr,"Cannot encode native metadata: %s\n",error.description.UTF8String);return 3;}
        fwrite(json.bytes,1,json.length,stdout);fputc('\n',stdout);return 0;
    }
}
