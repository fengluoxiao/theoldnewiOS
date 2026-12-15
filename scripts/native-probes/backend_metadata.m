/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
// An iOS27 host fixture reads loaded framework metadata. Its native launch
// scaffolding is independent of guest UIKit, resources and application UI.
#import <Foundation/Foundation.h>
#import <CoreText/CoreText.h>
#import <QuartzCore/QuartzCore.h>
#import <UIKit/UIKit.h>
#import <TargetConditionals.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include "runloop_reference.inc"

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
static NSArray *Ivars(Class cls) {
    unsigned int count=0;Ivar *ivars=class_copyIvarList(cls,&count);
    NSMutableArray *result=[NSMutableArray new];
    for(unsigned int i=0;i<count;i++) {
        const char *name=ivar_getName(ivars[i]),*encoding=ivar_getTypeEncoding(ivars[i]);
        [result addObject:@{@"name":name?@(name):@"",@"encoding":encoding?@(encoding):@"",
            @"offset":@(ivar_getOffset(ivars[i]))}];
    }
    free(ivars);return result;
}
static NSURL *ReportURL(NSString *name) {
    NSURL *directory=[NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
    [NSFileManager.defaultManager createDirectoryAtURL:directory withIntermediateDirectories:YES attributes:nil error:NULL];
    return [directory URLByAppendingPathComponent:name];
}
static void Stage(NSString *value) {
    [value writeToURL:ReportURL(@"native-stage.log") atomically:YES encoding:NSUTF8StringEncoding error:NULL];
}
static int CollectMetadata(void) {
    @autoreleasepool {
        Stage(@"reading native system version");
        NSString *version=UIDevice.currentDevice.systemVersion;
        if(!TARGET_OS_SIMULATOR || ![version hasPrefix:@"27."]) {
            fprintf(stderr,"An actual iOS 27 simulator runtime is required\n");return 2;
        }
        NSMutableArray *images=[NSMutableArray new];
        NSMutableArray *handles=[NSMutableArray new];
        for(NSString *path in @[@"/System/Library/Frameworks/CoreText.framework/CoreText",
            @"/System/Library/Frameworks/Foundation.framework/Foundation",@"/System/Library/Frameworks/QuartzCore.framework/QuartzCore",
            @"/System/Library/PrivateFrameworks/FrontBoardServices.framework/FrontBoardServices",
            @"/System/Library/PrivateFrameworks/BackBoardServices.framework/BackBoardServices",
            @"/System/Library/PrivateFrameworks/GraphicsServices.framework/GraphicsServices",
            @"/System/Library/PrivateFrameworks/BaseBoard.framework/BaseBoard"]) {
            Stage([@"querying loaded image " stringByAppendingString:path]);
            // Do not run a private framework's initialization just to inspect
            // it. Absence here means not loaded in this native app process.
            void *image=dlopen(path.UTF8String,RTLD_LAZY|RTLD_LOCAL|RTLD_NOLOAD);
            if(image)[handles addObject:[NSValue valueWithPointer:image]];
            [images addObject:@{@"image":path,@"already_loaded":@(image!=NULL)}];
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
            Stage([@"reading class " stringByAppendingString:name]);
            Class cls=NSClassFromString(name);
            NSMutableDictionary *entry=[@{@"name":name,@"available":@(cls!=Nil)}mutableCopy];
            if(cls) {
                Class parent=class_getSuperclass(cls);const char *image=class_getImageName(cls);
                entry[@"superclass"]=parent?@(class_getName(parent)):(id)NSNull.null;
                entry[@"image"]=image?@(image):(id)NSNull.null;
                entry[@"instance_methods"]=Methods(cls);entry[@"class_methods"]=Methods(object_getClass(cls));
                entry[@"instance_bytes"]=@(class_getInstanceSize(cls));entry[@"ivars"]=Ivars(cls);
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
            Stage([@"reading export " stringByAppendingString:name]);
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
        Stage(@"running native public CF callback reference");
        NSDictionary *reference=ONRunLoopReference();
        NSDictionary *report=@{@"evidence":@"Native iOS27 class/method/export availability and CF callbacks only; no old application or compatibility pass.",
            @"system_version":version,@"simulator":@(TARGET_OS_SIMULATOR),@"pointer_bytes":@(sizeof(void *)),
            @"cgfloat_bytes":@(sizeof(CGFloat)),@"coretext_type_id":@(CTFontGetTypeID()),@"images":images,@"classes":classes,@"symbols":symbols,
            @"runloop_reference":reference};
        NSError *error=nil;NSData *json=[NSJSONSerialization dataWithJSONObject:report options:NSJSONWritingSortedKeys error:&error];
        if(!json){fprintf(stderr,"Cannot encode native metadata: %s\n",error.description.UTF8String);return 3;}
        if(![json writeToURL:ReportURL(@"native-backend-contracts.json") options:NSDataWritingAtomic error:&error]) {
            fprintf(stderr,"Cannot write native metadata: %s\n",error.description.UTF8String);return 4;
        }
        fwrite(json.bytes,1,json.length,stdout);fputc('\n',stdout);return 0;
    }
}

static void ScheduleCollection(void) {
    static dispatch_once_t once;
    dispatch_once(&once,^{dispatch_async(dispatch_get_main_queue(),^{
        int status=CollectMetadata();Stage(status==0?@"metadata complete":@"metadata failed");exit(status);
    });});
}

@interface ONMetadataSceneDelegate:NSObject<UIWindowSceneDelegate>
@property(nonatomic,strong)UIWindow *window;
@end
@implementation ONMetadataSceneDelegate
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    if(![scene isKindOfClass:UIWindowScene.class])return;
    Stage(@"native scene connected");
    self.window=[[UIWindow alloc]initWithWindowScene:(UIWindowScene *)scene];
    self.window.rootViewController=[UIViewController new];[self.window makeKeyAndVisible];
    ScheduleCollection();
}
@end
@interface ONMetadataAppDelegate:NSObject<UIApplicationDelegate>
@end
@implementation ONMetadataAppDelegate
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options {
    Stage(@"native application launched");ScheduleCollection();return YES;
}
- (UISceneConfiguration *)application:(UIApplication *)application configurationForConnectingSceneSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    UISceneConfiguration *configuration=[[UISceneConfiguration alloc]initWithName:@"Metadata" sessionRole:session.role];
    configuration.delegateClass=ONMetadataSceneDelegate.class;return configuration;
}
@end
int main(int argc,char **argv) {
    @autoreleasepool {return UIApplicationMain(argc,argv,nil,NSStringFromClass(ONMetadataAppDelegate.class));}
}
