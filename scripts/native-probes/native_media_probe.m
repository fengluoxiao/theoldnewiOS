#import <MediaPlayer/MediaPlayer.h>
#import <JavaScriptCore/JavaScriptCore.h>
#include <pthread.h>
int32_t oldnewios_ci_media_authorization(void){return (int32_t)MPMediaLibrary.authorizationStatus;}
int64_t oldnewios_ci_media_song_count(void){
    if(MPMediaLibrary.authorizationStatus!=MPMediaLibraryAuthorizationStatusAuthorized)return -2;
    NSArray *items=MPMediaQuery.songsQuery.items;return items?(int64_t)items.count:-1;
}
// Isolated metadata oracles also run on simulators with an empty media library.
// They exercise the production adapter, without adding tracks or permissions.
@interface OldNewiOSMediaPropertyOracle : MPMediaItem
@property(nonatomic) BOOL oracleCloud;
@end
@implementation OldNewiOSMediaPropertyOracle
- (BOOL)isCloudItem{return self.oracleCloud;}
- (id)valueForProperty:(NSString *)key{
    if([key isEqualToString:MPMediaItemPropertyAlbumPersistentID])return @1234;
    if([key isEqualToString:MPMediaItemPropertyGenrePersistentID])return @5678;
    return nil;
}
@end
int32_t oldnewios_ci_media_property_adapter(void){
    @autoreleasepool{
        OldNewiOSMediaPropertyOracle *item=[OldNewiOSMediaPropertyOracle new];
        item.oracleCloud=NO;
        if(![propertyValue(item,@"isLocal") isEqual:@YES])return 1;
        item.oracleCloud=YES;
        if(![propertyValue(item,@"isLocal") isEqual:@NO])return 2;
        if(![propertyValue(item,@"albumPID") isEqual:@1234])return 3;
        if(![propertyValue(item,@"genrePID") isEqual:@5678])return 4;
        if(propertyValue(item,@"unsupportedProperty")!=nil)return 5;
        if(![nativePropertyKey(@"playlistPersistentID") isEqual:MPMediaPlaylistPropertyPersistentID])return 6;
        if(![nativePropertyKey(@"externalVendorDisplayName") isEqual:MPMediaPlaylistPropertyAuthorDisplayName])return 7;
        if(![nativePropertyKey(@"descriptionInfo") isEqual:MPMediaPlaylistPropertyDescriptionText])return 8;
        return 0;
    }
}

@interface OldNewiOSAppearanceOracle : UIViewController
@property(nonatomic,strong) NSMutableArray<NSNumber *> *events;
@property(nonatomic) BOOL childOracle;
@property(nonatomic) BOOL suppressForwarding;
@end
@implementation OldNewiOSAppearanceOracle
- (BOOL)shouldAutomaticallyForwardAppearanceMethods{return !self.suppressForwarding;}
- (void)viewWillAppear:(BOOL)a{[self.events addObject:@(1+self.childOracle)];[super viewWillAppear:a];}
- (void)viewDidAppear:(BOOL)a{[self.events addObject:@(3+self.childOracle)];[super viewDidAppear:a];}
- (void)viewWillDisappear:(BOOL)a{[self.events addObject:@(5+self.childOracle)];[super viewWillDisappear:a];}
- (void)viewDidDisappear:(BOOL)a{[self.events addObject:@(7+self.childOracle)];[super viewDidDisappear:a];}
@end
uint64_t oldnewios_ci_controller_appearance_oracle(void){
    @autoreleasepool{
        OldNewiOSAppearanceOracle *parent=[OldNewiOSAppearanceOracle new];
        OldNewiOSAppearanceOracle *child=[OldNewiOSAppearanceOracle new];
        if(parent.title!=nil)return 0;
        NSMutableArray *events=[NSMutableArray new];parent.events=events;child.events=events;child.childOracle=YES;
        [parent addChildViewController:child];[parent.view addSubview:child.view];[child didMoveToParentViewController:parent];
        [parent beginAppearanceTransition:YES animated:NO];[parent endAppearanceTransition];
        [parent beginAppearanceTransition:NO animated:YES];[parent endAppearanceTransition];
        [parent beginAppearanceTransition:YES animated:NO];[parent beginAppearanceTransition:YES animated:NO];
        [parent endAppearanceTransition];[parent endAppearanceTransition];
        parent.suppressForwarding=YES;
        [parent beginAppearanceTransition:NO animated:NO];[parent endAppearanceTransition];
        if(events.count>14)return UINT64_MAX;
        uint64_t code=((uint64_t)events.count)<<56;
        for(NSUInteger i=0;i<events.count;i++)code|=[(NSNumber *)events[i] unsignedLongLongValue]<<(i*4);
        [child removeFromParentViewController];
        return code;
    }
}
@protocol OldNewiOSNilOracleExport <JSExport>
- (id)nilObject;
@end
@interface OldNewiOSNilOracle : NSObject <OldNewiOSNilOracleExport>
@end
@implementation OldNewiOSNilOracle
- (id)nilObject{return nil;}
@end
static void *oldnewios_ci_js_nil_worker(void *output){
    @autoreleasepool {
        JSContext *context=[JSContext new];context[@"oracle"]=[OldNewiOSNilOracle new];
        JSValue *direct=[JSValue valueWithObject:nil inContext:context];
        JSValue *returned=[context evaluateScript:@"oracle.nilObject()"];
        *(uint32_t *)output=(direct.isUndefined?1:0)|(direct.isNull?2:0)|(returned.isUndefined?4:0)|(returned.isNull?8:0);
    }
    return NULL;
}
uint32_t oldnewios_ci_js_nil_kinds(void){
    // A dispatch_sync block may run inline on the caller's coroutine stack.
    // Use a real pthread, as the production JSC worker already does.
    uint32_t result=UINT32_MAX;pthread_t thread;
    if(pthread_create(&thread,NULL,oldnewios_ci_js_nil_worker,&result))return UINT32_MAX;
    if(pthread_join(thread,NULL))return UINT32_MAX;
    return result;
}
