#import <MediaPlayer/MediaPlayer.h>
#import <JavaScriptCore/JavaScriptCore.h>
#import <AVFoundation/AVFoundation.h>
#include <pthread.h>
#include <math.h>
@interface OldNewiOSTraitOracle:UIViewController
@property NSInteger traitEvents;
@end
@implementation OldNewiOSTraitOracle
- (void)traitCollectionDidChange:(UITraitCollection *)previous {
    [super traitCollectionDidChange:previous];self.traitEvents++;
}
@end
int32_t oldnewios_ci_traits(void) {
    @autoreleasepool {
        UIViewController *parent=[UIViewController new];OldNewiOSTraitOracle *child=[OldNewiOSTraitOracle new];
        [parent addChildViewController:child];[parent.view addSubview:child.view];[child didMoveToParentViewController:parent];
        [parent setOverrideTraitCollection:[UITraitCollection traitCollectionWithHorizontalSizeClass:UIUserInterfaceSizeClassCompact] forChildViewController:child];
        [child.view layoutIfNeeded];if(child.traitCollection.horizontalSizeClass!=UIUserInterfaceSizeClassCompact)return 1;
        [parent setOverrideTraitCollection:[UITraitCollection traitCollectionWithHorizontalSizeClass:UIUserInterfaceSizeClassRegular] forChildViewController:child];
        [child.view layoutIfNeeded];if(child.traitCollection.horizontalSizeClass!=UIUserInterfaceSizeClassRegular)return 2;
        if(child.view.traitCollection.horizontalSizeClass!=UIUserInterfaceSizeClassRegular)return 3;
        // Modern UIKit can defer legacy callbacks offscreen; values must still inherit.
        [parent setOverrideTraitCollection:nil forChildViewController:child];
    }return 0;
}
int32_t oldnewios_ci_media_authorization(void){return (int32_t)MPMediaLibrary.authorizationStatus;}
@interface OldNewiOSGeometryOracle:NSObject
@property(nonatomic,strong) NSMutableArray *changes;
@end
@implementation OldNewiOSGeometryOracle
- (void)observeValueForKeyPath:(NSString *)key ofObject:(id)object change:(NSDictionary *)change context:(void *)context {
    if(!self.changes)self.changes=[NSMutableArray new];
    [self.changes addObject:@{@"key":key,@"change":change}];
}
@end
int32_t oldnewios_ci_container_geometry(void) {
    @autoreleasepool {
        UIScrollView *scroll=[UIScrollView new];UIViewController *child=[UIViewController new];
        if(child.viewIfLoaded)return 1;
        OldNewiOSGeometryOracle *observer=[OldNewiOSGeometryOracle new];
        for(NSString *key in @[@"contentSize",@"contentOffset",@"contentInset"])
            [scroll addObserver:observer forKeyPath:key options:NSKeyValueObservingOptionOld|NSKeyValueObservingOptionNew context:NULL];
        [child addObserver:observer forKeyPath:@"preferredContentSize" options:NSKeyValueObservingOptionOld|NSKeyValueObservingOptionNew context:NULL];
        scroll.contentSize=CGSizeMake(320,640);scroll.contentOffset=CGPointMake(4,9);scroll.contentInset=UIEdgeInsetsMake(1,2,3,4);
        [child setValue:[NSValue valueWithCGSize:CGSizeMake(280,140)] forKey:@"preferredContentSize"];
        if(!CGSizeEqualToSize([[child valueForKey:@"preferredContentSize"] CGSizeValue],CGSizeMake(280,140)))return 2;
        BOOL size=NO,offset=NO,inset=NO,preferred=NO;
        for(NSDictionary *event in observer.changes){
            NSString *key=event[@"key"];NSDictionary *change=event[@"change"];
            id old=change[NSKeyValueChangeOldKey],value=change[NSKeyValueChangeNewKey];
            if(![old isKindOfClass:NSValue.class]||![value isKindOfClass:NSValue.class])return 3;
            if([key isEqual:@"contentSize"])size|=CGSizeEqualToSize([old CGSizeValue],CGSizeZero)&&CGSizeEqualToSize([value CGSizeValue],CGSizeMake(320,640));
            if([key isEqual:@"contentOffset"])offset|=CGPointEqualToPoint([value CGPointValue],CGPointMake(4,9));
            if([key isEqual:@"contentInset"])inset|=UIEdgeInsetsEqualToEdgeInsets([value UIEdgeInsetsValue],UIEdgeInsetsMake(1,2,3,4));
            if([key isEqual:@"preferredContentSize"])preferred|=CGSizeEqualToSize([value CGSizeValue],CGSizeMake(280,140));
        }
        for(NSString *key in @[@"contentSize",@"contentOffset",@"contentInset"])[scroll removeObserver:observer forKeyPath:key];
        [child removeObserver:observer forKeyPath:@"preferredContentSize"];
        return size&&offset&&inset&&preferred?0:4;
    }
}
int32_t oldnewios_ci_scalar_maps(void) {
    @autoreleasepool { @try {
        uintptr_t keys[]={1,0x7fffffffU,0x80000000U,0xffffffffU};
        NSUInteger options[]={0x102,0x502};
        NSMapTable *objects=[NSMapTable strongToStrongObjectsMapTable];
        NSMutableString *original=[@"equal" mutableCopy];NSString *equal=[@"equal" mutableCopy];
        NSMapInsertKnownAbsent(objects,(__bridge const void *)original,(__bridge const void *)@10);
        void *old=NSMapInsertIfAbsent(objects,(__bridge const void *)equal,(__bridge const void *)@20);
        // Check the SDK's actual returned pointer as well as the stored value.
        if(old!=(__bridge void *)original)return 11;
        void *originalKey=NULL,*oldValue=NULL;
        if(!NSMapMember(objects,(__bridge const void *)equal,&originalKey,&oldValue)||originalKey!=(__bridge void *)original||oldValue!=(__bridge void *)@10)return 12;
        if(NSAllMapTableKeys(objects).count!=1||NSAllMapTableValues(objects).count!=1)return 13;
        for(NSUInteger mode=0;mode<2;mode++) {
            NSMapTable *map=[[NSMapTable alloc] initWithKeyOptions:options[mode] valueOptions:0 capacity:4];
            for(NSUInteger i=0;i<4;i++)NSMapInsert(map,(const void *)keys[i],(__bridge const void *)@(i+10));
            if(map.count!=4)return 1;
            for(NSUInteger i=0;i<4;i++)if([(__bridge id)NSMapGet(map,(const void *)keys[i]) unsignedIntegerValue]!=i+10)return 2;
            NSMapInsert(map,(const void *)keys[0],(__bridge const void *)@99);
            NSMapTable *copy=[map copy];
            if(copy.count!=4||[(__bridge id)NSMapGet(copy,(const void *)keys[0]) unsignedIntegerValue]!=99)return 3;
            NSMapRemove(map,(const void *)keys[0]);
            if(NSMapGet(map,(const void *)keys[0])!=NULL||copy.count!=4)return 4;
        }
        NSMapTable *raw=[[NSMapTable alloc] initWithKeyOptions:0x502 valueOptions:0x502 capacity:1];
        NSMapInsert(raw,(const void *)1,(const void *)0x87654321U);
        if(NSMapGet(raw,(const void *)1)!=(const void *)0x87654321U)return 5;
        NSMapInsert(raw,(const void *)0xffffffffU,(const void *)0xabcdef01U);
        NSMapEnumerator cursor=NSEnumerateMapTable(raw);void *key=NULL,*value=NULL;NSUInteger seen=0;
        // Enumeration takes a snapshot and never messages integer pointers.
        NSMapRemove(raw,(const void *)1);
        while(NSNextMapEnumeratorPair(&cursor,&key,&value)) {
            if(key==(void *)1&&value==(void *)0x87654321U)seen|=1;
            else if(key==(void *)0xffffffffU&&value==(void *)0xabcdef01U)seen|=2;
            else return 6;
        }
        if(seen!=3)return 7;
        NSEndMapTableEnumeration(&cursor);NSEndMapTableEnumeration(&cursor);
        cursor=NSEnumerateMapTable(raw);
        if(!NSNextMapEnumeratorPair(&cursor,NULL,NULL))return 8;
        NSEndMapTableEnumeration(&cursor);
        if(NSNextMapEnumeratorPair(&cursor,NULL,NULL))return 9;
        NSResetMapTable(raw);cursor=NSEnumerateMapTable(raw);
        if(NSNextMapEnumeratorPair(&cursor,NULL,NULL))return 10;
        NSEndMapTableEnumeration(&cursor);
    } @catch(NSException *error) { NSLog(@"[CI-SCALAR-MAP] %@",error);return 99; } }
    return 0;
}
static NSDictionary *ci_media_decoded(void *bytes,uint32_t length) {
    if(!bytes)return @{};
    NSData *copy=[NSData dataWithBytes:bytes length:length];
    oldnewios_media_bytes_free(bytes);
    return [NSPropertyListSerialization propertyListWithData:copy options:0 format:NULL error:NULL] ?: @{};
}
int32_t oldnewios_ci_imported_media(void) {
    @autoreleasepool {
        const char *current=getenv("OLDNEWIOS_IMPORTED_MUSIC_ROOT");
        NSString *previous=current?[NSString stringWithUTF8String:current]:nil;
        NSURL *root=[NSURL fileURLWithPath:[NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString] isDirectory:YES];
        NSURL *folder=[root URLByAppendingPathComponent:@"Tracks"];
        [NSFileManager.defaultManager createDirectoryAtURL:folder withIntermediateDirectories:YES attributes:nil error:NULL];
        int32_t result=0;
        @try {
            NSURL *file=[folder URLByAppendingPathComponent:@"fixture.wav"];
            AVAudioFormat *format=[[AVAudioFormat alloc] initStandardFormatWithSampleRate:8000 channels:1];
            AVAudioPCMBuffer *buffer=[[AVAudioPCMBuffer alloc] initWithPCMFormat:format frameCapacity:32000];
            buffer.frameLength=32000;
            for(NSUInteger i=0;i<32000;i++)buffer.floatChannelData[0][i]=0.1f*sinf(i*2*M_PI*440/8000);
            NSError *failure=nil;
            AVAudioFile *writer=[[AVAudioFile alloc] initForWriting:file settings:format.settings error:&failure];
            if(!writer||![writer writeFromBuffer:buffer error:&failure])return 1;
            writer=nil;
            [NSFileManager.defaultManager copyItemAtURL:file toURL:[folder URLByAppendingPathComponent:@"second.wav"] error:NULL];
            NSDictionary *one=@{@"persistentID":@0x4000000000000011ULL,@"title":@"Alpha",@"artist":@"Test artist",@"albumTitle":@"Test album",@"playbackDuration":@4,@"file":@"fixture.wav"};
            NSDictionary *two=@{@"persistentID":@0x4000000000000012ULL,@"title":@"Beta",@"artist":@"Test artist",@"albumTitle":@"Test album",@"playbackDuration":@4,@"file":@"second.wav"};
            NSDictionary *invalid=@{@"persistentID":@9,@"file":@"../outside.wav"};
            [@{@"version":@1,@"modified":NSDate.date,@"tracks":@[one,two,invalid]} writeToURL:[root URLByAppendingPathComponent:@"catalog.plist"] atomically:YES];
            setenv("OLDNEWIOS_IMPORTED_MUSIC_ROOT",root.path.UTF8String,1);
            if(oldnewios_media_authorization()!=3)return 2;
            uint32_t length=0;
            void *raw=oldnewios_media_query_copy(0,-1,NULL,0,3,&length);
            NSDictionary *all=ci_media_decoded(raw,length);
            if([all[@"items"] count]!=2||[all[@"collections"] count]!=2)return 3;
            if([all[@"itemSections"][0][@"length"] unsignedIntegerValue]!=2)return 14;
            raw=oldnewios_media_query_copy(1,-1,NULL,0,2,&length);
            if([ci_media_decoded(raw,length)[@"collections"] count]!=1)return 4;
            NSData *filter=[NSPropertyListSerialization dataWithPropertyList:@[@{@"property":@"title",@"value":@"bet",@"comparison":@1}] format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
            raw=oldnewios_media_query_copy(0,-1,filter.bytes,(uint32_t)filter.length,1,&length);
            if([ci_media_decoded(raw,length)[@"items"] count]!=1)return 5;
            raw=oldnewios_media_item_property_copy(0x4000000000000011ULL,"assetURL",&length);
            NSString *asset=ci_media_decoded(raw,length)[@"value"];
            if(![asset hasSuffix:@"/var/mobile/Media/Imported/fixture.wav"])return 6;
            uint64_t ids[]={0x4000000000000011ULL,0x4000000000000012ULL};
            oldnewios_media_notifications(1,1);
            if(oldnewios_media_player_command(1,10,0,ids,2)!=0||oldnewios_media_player_command(1,0,0,NULL,0)!=0)return 7;
            NSDate *deadline=[NSDate dateWithTimeIntervalSinceNow:5];
            double elapsed=0;
            do {
                [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]];
                raw=oldnewios_media_player_copy(1,&length);
                NSDictionary *snapshot=ci_media_decoded(raw,length);
                elapsed=[snapshot[@"time"] doubleValue];
                if(snapshot[@"error"])return 8;
            }while(elapsed<0.1&&deadline.timeIntervalSinceNow>0);
            if(elapsed<0.1)return 9;
            if(oldnewios_media_player_command(1,1,0,NULL,0)!=0)return 10;
            if(oldnewios_media_player_command(1,3,0,NULL,0)!=0)return 11;
            raw=oldnewios_media_player_copy(1,&length);
            NSDictionary *next=ci_media_decoded(raw,length);
            if([next[@"item"][@"persistentID"] unsignedLongLongValue]!=ids[1])return 12;
            raw=oldnewios_media_events_copy(&length);
            id events=ci_media_decoded(raw,length);
            if(![events isKindOfClass:NSArray.class]||![events count])return 13;
        }@catch(NSException *exception){NSLog(@"[CI-IMPORTED-MEDIA] %@",exception);result=99;}
        @finally {
            oldnewios_media_end_guest();
            if(previous)setenv("OLDNEWIOS_IMPORTED_MUSIC_ROOT",previous.UTF8String,1);
            else unsetenv("OLDNEWIOS_IMPORTED_MUSIC_ROOT");
            [NSFileManager.defaultManager removeItemAtURL:root error:NULL];
        }
        return result;
    }
}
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
