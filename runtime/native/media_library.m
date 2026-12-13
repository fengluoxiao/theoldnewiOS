/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <Foundation/Foundation.h>
#import <MediaPlayer/MediaPlayer.h>
#import <UIKit/UIKit.h>
#import "local_media.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static void *copyPlist(id object, uint32_t *length) {
    NSData *data=[NSPropertyListSerialization dataWithPropertyList:object format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
    if(!data || data.length>UINT32_MAX){*length=0;return NULL;}
    void *bytes=malloc(data.length);if(!bytes){*length=0;return NULL;}
    memcpy(bytes,data.bytes,data.length);*length=(uint32_t)data.length;return bytes;
}
static NSString *nativePropertyKey(NSString *key) {
    // Preserve the original ABI spelling while using the host SDK's keys.
    if([key isEqualToString:@"albumPID"])return MPMediaItemPropertyAlbumPersistentID;
    if([key isEqualToString:@"artistPID"])return MPMediaItemPropertyArtistPersistentID;
    if([key isEqualToString:@"albumArtistPID"])return MPMediaItemPropertyAlbumArtistPersistentID;
    if([key isEqualToString:@"genrePID"])return MPMediaItemPropertyGenrePersistentID;
    if([key isEqualToString:@"composerPID"])return MPMediaItemPropertyComposerPersistentID;
    if([key isEqualToString:@"podcastPID"])return MPMediaItemPropertyPodcastPersistentID;
    if([key isEqualToString:@"playlistPersistentID"])return MPMediaPlaylistPropertyPersistentID;
    if([key isEqualToString:@"externalVendorDisplayName"])return MPMediaPlaylistPropertyAuthorDisplayName;
    if([key isEqualToString:@"descriptionInfo"])return MPMediaPlaylistPropertyDescriptionText;
    return key;
}
static id propertyValue(MPMediaEntity *entity, NSString *key) {
    @try {
        // iOS 9 exposes isLocal; the public modern equivalent is the inverse
        // of isCloudItem (items available only in iCloud). Do not infer it from
        // assetURL: protected local items can have no publicly readable URL.
        if([key isEqualToString:@"isLocal"] && [entity isKindOfClass:MPMediaItem.class])
            return @(![(MPMediaItem *)entity isCloudItem]);
        id value=[entity valueForProperty:nativePropertyKey(key)];
        if([value isKindOfClass:NSURL.class])return [value absoluteString];
        if([value isKindOfClass:NSString.class]||[value isKindOfClass:NSNumber.class]||[value isKindOfClass:NSDate.class])return value;
    } @catch(NSException *e) { NSLog(@"[MEDIA-LIBRARY] unavailable property %@: %@",key,e.reason); }
    return nil;
}
static NSDictionary *itemRecord(MPMediaItem *item) {
    // Query results carry identity. Fetch individual fields only when guest
    // code asks: eagerly reading every lyric/date/artwork for the entire
    // library can exhaust the device before its first library view appears.
    return @{@"persistentID":@(item.persistentID),@"_nativeItem":@YES};
}
static NSArray *itemRecords(NSArray<MPMediaItem *> *items) {
    NSMutableArray *result=[NSMutableArray new];for(MPMediaItem *item in items){@autoreleasepool{[result addObject:itemRecord(item)];}}return result;
}
// Keep a small working set, rather than recreating a MediaLibrary SQL query
// for every property of the same song. Never retain the entire user's library.
static NSCache<NSNumber *,MPMediaItem *> *itemCache(void) {
    static NSCache *cache;static dispatch_once_t once;
    dispatch_once(&once,^{cache=[NSCache new];cache.countLimit=128;});return cache;
}
static MPMediaItem *itemWithID(uint64_t identifier) {
    NSCache *cache=itemCache();MPMediaItem *item=[cache objectForKey:@(identifier)];
    if(item)return item;
    MPMediaQuery *query=[MPMediaQuery new];
    [query addFilterPredicate:[MPMediaPropertyPredicate predicateWithValue:@(identifier) forProperty:MPMediaItemPropertyPersistentID]];
    item=query.items.firstObject;if(item)[cache setObject:item forKey:@(identifier)];return item;
}
void *oldnewios_media_item_property_copy(uint64_t identifier,const char *property,uint32_t *length) {
    @autoreleasepool{@try{
        if(ONImportedMediaEnabled()){
            id value=property?ONImportedProperty(identifier,[NSString stringWithUTF8String:property]):nil;
            return copyPlist(value?@{@"value":value}:@{},length);
        }
        if(MPMediaLibrary.authorizationStatus!=MPMediaLibraryAuthorizationStatusAuthorized)return copyPlist(@{@"error":@"Media library access is not authorized"},length);
        MPMediaItem *item=itemWithID(identifier);if(!item)return copyPlist(@{},length);
        if(!property)return copyPlist(@{},length);
        NSString *key=[NSString stringWithUTF8String:property];id value;
        if([key isEqualToString:@"_artworkBounds"]){MPMediaItemArtwork *art=item.artwork;if(art){CGRect b=art.bounds;value=@{@"x":@(b.origin.x),@"y":@(b.origin.y),@"width":@(b.size.width),@"height":@(b.size.height)};}}
        else value=propertyValue(item,key);
        return copyPlist(value?@{@"value":value}:@{},length);
    }@catch(NSException *e){return copyPlist(@{@"error":e.reason?:@"Media property query failed"},length);}}
}
int32_t oldnewios_media_authorization(void){return ONImportedMediaEnabled()?3:(int32_t)MPMediaLibrary.authorizationStatus;}
void oldnewios_media_bytes_free(void *bytes){free(bytes);}
void *oldnewios_media_query_copy(int32_t kind,int32_t grouping,const uint8_t *predicates,uint32_t size,int32_t fields,uint32_t *length) {
    @autoreleasepool {@try {
        if(ONImportedMediaEnabled())return copyPlist(ONImportedQuery(kind,grouping,predicates&&size?[NSData dataWithBytes:predicates length:size]:nil,fields),length);
        if(MPMediaLibrary.authorizationStatus!=MPMediaLibraryAuthorizationStatusAuthorized)
            return copyPlist(@{@"authorization":@(MPMediaLibrary.authorizationStatus)},length);
        MPMediaQuery *query;
        switch(kind){
            case -1:query=[MPMediaQuery new];break;
            case 1:query=MPMediaQuery.albumsQuery;break;case 2:query=MPMediaQuery.artistsQuery;break;
            case 3:query=MPMediaQuery.playlistsQuery;break;case 4:query=MPMediaQuery.podcastsQuery;break;
            case 5:query=MPMediaQuery.audiobooksQuery;break;case 6:query=MPMediaQuery.composersQuery;break;
            case 7:query=MPMediaQuery.compilationsQuery;break;case 8:query=MPMediaQuery.genresQuery;break;
            default:query=MPMediaQuery.songsQuery;
        }
        if(grouping>=0)query.groupingType=(MPMediaGrouping)grouping;
        if(predicates&&size){
            id list=[NSPropertyListSerialization propertyListWithData:[NSData dataWithBytes:predicates length:size] options:0 format:NULL error:NULL];
            if(![list isKindOfClass:NSArray.class])return copyPlist(@{@"error":@"Invalid query predicates"},length);
            for(NSDictionary *p in list){
                NSString *key=p[@"property"];id value=p[@"value"];
                if([key isEqualToString:@"isLocal"] && [value isKindOfClass:NSNumber.class]){
                    key=MPMediaItemPropertyIsCloudItem;value=@(![value boolValue]);
                }else key=nativePropertyKey(key);
                [query addFilterPredicate:[MPMediaPropertyPredicate predicateWithValue:value forProperty:key comparisonType:[p[@"comparison"] integerValue]]];
            }
        }
        NSMutableDictionary *result=[@{@"authorization":@(MPMediaLibrary.authorizationStatus),@"grouping":@(query.groupingType)} mutableCopy];
        if(fields&1){NSArray *items=query.items;if(items)result[@"items"]=itemRecords(items);
            NSMutableArray *sections=[NSMutableArray new];for(MPMediaQuerySection *section in query.itemSections)[sections addObject:@{@"title":section.title?:@"",@"location":@(section.range.location),@"length":@(section.range.length)}];result[@"itemSections"]=sections;}
        NSArray *collections=(fields&2)?query.collections:nil;
        if(collections){
            NSMutableArray *groups=[NSMutableArray new];
            for(MPMediaItemCollection *collection in collections){
                NSMutableDictionary *group=[@{@"mediaType":@(collection.mediaTypes),@"playlist":@([collection isKindOfClass:MPMediaPlaylist.class])} mutableCopy];
                group[@"groupingType"]=@(query.groupingType);
                NSArray *collectionItems=collection.items;if(collectionItems)group[@"items"]=itemRecords(collectionItems);
                for(NSString *key in @[@"persistentID",@"name",@"playlistPersistentID",@"externalVendorDisplayName",@"descriptionInfo",@"playlistAttributes",@"cloudGlobalID"]){id value=propertyValue(collection,key);if(value)group[key]=value;}
                [groups addObject:group];
            }
            result[@"collections"]=groups;
            NSMutableArray *sections=[NSMutableArray new];for(MPMediaQuerySection *section in query.collectionSections)[sections addObject:@{@"title":section.title?:@"",@"location":@(section.range.location),@"length":@(section.range.length)}];result[@"collectionSections"]=sections;
        }
        return copyPlist(result,length);
    }@catch(NSException *e){return copyPlist(@{@"error":e.reason?:@"Media query failed"},length);}}
}
static NSMutableDictionary *permissions(void){static NSMutableDictionary *r;static dispatch_once_t once;dispatch_once(&once,^{r=[NSMutableDictionary new];});return r;}
uint64_t oldnewios_media_request_authorization(void){
    static uint64_t counter;uint64_t token;NSMutableDictionary *r=permissions();
    @synchronized(r){token=++counter;r[@(token)]=@(-1);}
    if(ONImportedMediaEnabled()){@synchronized(r){r[@(token)]=@3;}return token;}
    [MPMediaLibrary requestAuthorization:^(MPMediaLibraryAuthorizationStatus status){@synchronized(r){if(r[@(token)])r[@(token)]=@(status);}}];return token;
}
int32_t oldnewios_media_poll_authorization(uint64_t token){NSMutableDictionary *r=permissions();@synchronized(r){return r[@(token)]?[r[@(token)] intValue]:-2;}}
void oldnewios_media_forget_authorization(uint64_t token){NSMutableDictionary *r=permissions();@synchronized(r){[r removeObjectForKey:@(token)];}}
static MPMusicPlayerController *player(int32_t kind){return kind==0?MPMusicPlayerController.systemMusicPlayer:MPMusicPlayerController.applicationMusicPlayer;}
static BOOL applicationPlayerUsed;
void *oldnewios_media_player_copy(int32_t kind,uint32_t *length){
    @autoreleasepool{@try{
        if(ONImportedMediaEnabled())return copyPlist(ONImportedPlayerSnapshot(kind),length);
        MPMusicPlayerController *p=player(kind);
        NSMutableDictionary *r=[@{@"state":@(p.playbackState),@"repeat":@(p.repeatMode),@"shuffle":@(p.shuffleMode),@"time":@(p.currentPlaybackTime),@"volume":@(p.volume),@"index":@(p.indexOfNowPlayingItem)} mutableCopy];
        if(p.nowPlayingItem)r[@"item"]=itemRecord(p.nowPlayingItem);return copyPlist(r,length);
    }@catch(NSException *e){return copyPlist(@{@"error":e.reason?:@"Media player unavailable"},length);}}
}
int32_t oldnewios_media_player_command(int32_t kind,int32_t command,double value,const uint64_t *ids,uint32_t count){
    @autoreleasepool{@try{
        if(ONImportedMediaEnabled())return ONImportedPlayerCommand(kind,command,value,ids,count);
        MPMusicPlayerController *p=player(kind);
        if(kind==1)applicationPlayerUsed=YES;
        switch(command){
            case 0:[p play];break;case 1:[p pause];break;case 2:[p stop];break;case 3:[p skipToNextItem];break;case 4:[p skipToPreviousItem];break;case 5:[p skipToBeginning];break;
            case 6:p.currentPlaybackTime=value;break;case 7:p.repeatMode=(MPMusicRepeatMode)value;break;case 8:p.shuffleMode=(MPMusicShuffleMode)value;break;case 9:p.volume=(float)value;break;
            case 10:{
                if(MPMediaLibrary.authorizationStatus!=MPMediaLibraryAuthorizationStatusAuthorized)return -2;
                NSMutableArray *items=[NSMutableArray new];
                for(uint32_t i=0;i<count;i++){
                    MPMediaItem *item=itemWithID(ids[i]);if(!item)return -3;[items addObject:item];
                }
                [p setQueueWithItemCollection:[MPMediaItemCollection collectionWithItems:items]];break;
            }
            case 11:{if(MPMediaLibrary.authorizationStatus!=MPMediaLibraryAuthorizationStatusAuthorized)return -2;MPMediaItem *item=count?itemWithID(ids[0]):nil;if(!item)return -3;p.nowPlayingItem=item;break;}
            case 12:[p beginSeekingForward];break;case 13:[p beginSeekingBackward];break;case 14:[p endSeeking];break;
            default:return -4;
        }
        return 0;
    }@catch(NSException *e){NSLog(@"[MEDIA-PLAYER] %@",e.reason);return -1;}}
}
void *oldnewios_media_library_copy(uint32_t *length){
    @autoreleasepool{@try{if(ONImportedMediaEnabled())return copyPlist(ONImportedLibrarySnapshot(),length);
        NSMutableDictionary *r=[@{@"authorization":@(MPMediaLibrary.authorizationStatus)} mutableCopy];
        NSDate *modified=MPMediaLibrary.defaultMediaLibrary.lastModifiedDate;if(modified)r[@"modified"]=modified;return copyPlist(r,length);
    }@catch(NSException *e){return copyPlist(@{@"error":e.reason?:@"Media library unavailable"},length);}}
}
void *oldnewios_media_artwork_copy(uint64_t persistentID,double width,double height,uint32_t *length){
    @autoreleasepool{@try{
        if(ONImportedMediaEnabled()){
            UIImage *image=ONImportedArtwork(persistentID,CGSizeMake(width,height));
            NSData *png=image?UIImagePNGRepresentation(image):nil;
            if(!png){*length=0;return NULL;}
            return copyPlist(@{@"png":png,@"orientation":@(image.imageOrientation),@"scale":@(image.scale)},length);
        }
        if(MPMediaLibrary.authorizationStatus!=MPMediaLibraryAuthorizationStatusAuthorized){*length=0;return NULL;}
        MPMediaItemArtwork *art=itemWithID(persistentID).artwork;UIImage *image=[art imageWithSize:CGSizeMake(width,height)];if(!image){*length=0;return NULL;}
        NSData *png=UIImagePNGRepresentation(image);if(!png){*length=0;return NULL;}
        return copyPlist(@{@"png":png,@"orientation":@(image.imageOrientation),@"scale":@(image.scale)},length);
    }@catch(NSException *e){NSLog(@"[MEDIA-ARTWORK] %@",e.reason);*length=0;return NULL;}}
}
static NSMutableArray *events(void){static NSMutableArray *r;static dispatch_once_t once;dispatch_once(&once,^{r=[NSMutableArray new];});return r;}
static NSMutableDictionary *observers(void){static NSMutableDictionary *r;static dispatch_once_t once;dispatch_once(&once,^{r=[NSMutableDictionary new];});return r;}
static uint64_t notificationEpoch;
void oldnewios_media_notifications(int32_t kind,int32_t enabled){
    NSMutableDictionary *r=observers();NSNumber *key=@(kind);
    @synchronized(r){
        NSArray *old=r[key];if((old!=nil)==(enabled!=0))return;
        for(id observer in old)[NSNotificationCenter.defaultCenter removeObserver:observer];[r removeObjectForKey:key];
        BOOL local=ONImportedMediaEnabled();
        if(!local){
            if(kind==2){if(enabled)[MPMediaLibrary.defaultMediaLibrary beginGeneratingLibraryChangeNotifications];else [MPMediaLibrary.defaultMediaLibrary endGeneratingLibraryChangeNotifications];}
            else{if(enabled)[player(kind) beginGeneratingPlaybackNotifications];else [player(kind) endGeneratingPlaybackNotifications];}
        }
        if(!enabled)return;
        NSArray *names=kind==2?@[MPMediaLibraryDidChangeNotification]:@[MPMusicPlayerControllerNowPlayingItemDidChangeNotification,MPMusicPlayerControllerPlaybackStateDidChangeNotification,MPMusicPlayerControllerVolumeDidChangeNotification];
        NSMutableArray *tokens=[NSMutableArray new];
        uint64_t epoch=notificationEpoch;
        id observed=local?ONImportedPlayerNotificationObject(kind):kind==2?MPMediaLibrary.defaultMediaLibrary:player(kind);
        for(NSString *name in names){id token=[NSNotificationCenter.defaultCenter addObserverForName:name object:observed queue:nil usingBlock:^(NSNotification *note){@synchronized(r){if(epoch!=notificationEpoch)return;NSMutableArray *e=events();@synchronized(e){if(e.count<1024)[e addObject:@{@"kind":@(kind),@"name":note.name}];}}}];[tokens addObject:token];}
        r[key]=tokens;
    }
}
void *oldnewios_media_events_copy(uint32_t *length){NSMutableArray *e=events();@synchronized(e){if(!e.count){*length=0;return NULL;}void *bytes=copyPlist([e copy],length);[e removeAllObjects];return bytes;}}
void oldnewios_media_end_guest(void){
    if(ONImportedMediaEnabled())ONImportedEndGuest();
    [itemCache() removeAllObjects];
    for(int32_t kind=0;kind<3;kind++)oldnewios_media_notifications(kind,0);
    NSMutableDictionary *r=observers();@synchronized(r){notificationEpoch++;NSMutableArray *e=events();@synchronized(e){[e removeAllObjects];}}
    if(applicationPlayerUsed){applicationPlayerUsed=NO;@try{[player(1) stop];[player(1) setQueueWithItemCollection:[MPMediaItemCollection collectionWithItems:@[]]];}@catch(NSException *e){NSLog(@"[MEDIA-PLAYER] application queue cleanup: %@",e.reason);}}
}
