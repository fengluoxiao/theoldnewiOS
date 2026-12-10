#import <MediaPlayer/MediaPlayer.h>
int32_t oldnewios_ci_media_authorization(void){return (int32_t)MPMediaLibrary.authorizationStatus;}
int64_t oldnewios_ci_media_song_count(void){
    if(MPMediaLibrary.authorizationStatus!=MPMediaLibraryAuthorizationStatusAuthorized)return -2;
    NSArray *items=MPMediaQuery.songsQuery.items;return items?(int64_t)items.count:-1;
}
