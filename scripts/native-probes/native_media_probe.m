#import <MediaPlayer/MediaPlayer.h>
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
