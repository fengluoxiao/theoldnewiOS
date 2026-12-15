/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import "local_media.h"
#import <AVFoundation/AVFoundation.h>
#import <MediaPlayer/MediaPlayer.h>
#include <stdlib.h>
#include <math.h>

static NSURL *musicRoot(void) {
    const char *path = getenv("OLDNEWIOS_IMPORTED_MUSIC_ROOT");
    return path && *path ? [NSURL fileURLWithPath:[NSString stringWithUTF8String:path] isDirectory:YES] : nil;
}
BOOL ONImportedMediaEnabled(void) { return musicRoot() != nil; }
static NSURL *ownedFile(NSString *name) {
    if (![name isKindOfClass:NSString.class] || !name.length || ![name isEqualToString:name.lastPathComponent]) return nil;
    NSURL *tracks = [[musicRoot() URLByAppendingPathComponent:@"Tracks" isDirectory:YES] URLByResolvingSymlinksInPath];
    NSURL *file = [[tracks URLByAppendingPathComponent:name] URLByResolvingSymlinksInPath];
    NSNumber *regular = nil;
    if (![file.path hasPrefix:[tracks.path stringByAppendingString:@"/"]] ||
        ![file getResourceValue:&regular forKey:NSURLIsRegularFileKey error:NULL] || !regular.boolValue) return nil;
    return file;
}
static NSArray<NSDictionary *> *tracks(void) {
    static NSObject *lock; static dispatch_once_t once;
    static NSString *previousPath; static NSDate *previousDate; static NSArray *cached;
    dispatch_once(&once,^{lock=[NSObject new];});
    NSURL *url = [musicRoot() URLByAppendingPathComponent:@"catalog.plist"];
    NSDate *modified = nil;
    [url getResourceValue:&modified forKey:NSURLContentModificationDateKey error:NULL];
    @synchronized(lock) {
        if (![previousPath isEqualToString:url.path] || ![previousDate isEqualToDate:modified]) {
            NSDictionary *catalog = url ? [NSDictionary dictionaryWithContentsOfURL:url] : nil;
            cached = [catalog[@"version"] integerValue] == 1 && [catalog[@"tracks"] isKindOfClass:NSArray.class] ? catalog[@"tracks"] : @[];
            previousPath = url.path; previousDate = modified;
        }
        return cached ?: @[];
    }
}
static NSDictionary *trackWithID(uint64_t identifier) {
    static NSObject *lock; static dispatch_once_t once;
    static NSArray *previous; static NSDictionary *index;
    dispatch_once(&once,^{lock=[NSObject new];});
    NSArray *snapshot=tracks();
    @synchronized(lock) {
        if(previous!=snapshot){
            NSMutableDictionary *next=[NSMutableDictionary new];
            for(NSDictionary *track in snapshot)if([track isKindOfClass:NSDictionary.class]&&[track[@"persistentID"] isKindOfClass:NSNumber.class])next[track[@"persistentID"]]=track;
            index=next;previous=snapshot;
        }
        NSDictionary *track=index[@(identifier)];
        return track&&ownedFile(track[@"file"])?track:nil;
    }
}
static NSNumber *groupID(NSString *domain, NSString *name) {
    NSData *bytes = [[domain stringByAppendingString:name ?: @""] dataUsingEncoding:NSUTF8StringEncoding];
    uint64_t hash = 14695981039346656037ULL;
    const uint8_t *p = bytes.bytes;
    for (NSUInteger i = 0; i < bytes.length; i++) hash = (hash ^ p[i]) * 1099511628211ULL;
    return @((hash & 0x3fffffffffffffffULL) | 0x4000000000000000ULL);
}
static NSDictionary *record(NSDictionary *track) {
    NSMutableDictionary *item = [track mutableCopy];
    item[@"_nativeItem"] = @YES;
    item[@"mediaType"] = @(MPMediaTypeMusic);
    item[@"isLocal"] = @YES;
    item[@"isCloudItem"] = @NO;
    item[@"hasProtectedAsset"] = @NO;
    item[@"isCompilation"] = @NO;
    item[@"playCount"] = @0;
    item[@"rating"] = @0;
    item[@"albumTrackNumber"] = track[@"albumTrackNumber"] ?: @0;
    item[@"albumTrackCount"] = track[@"albumTrackCount"] ?: @0;
    item[@"discNumber"] = track[@"discNumber"] ?: @0;
    item[@"discCount"] = track[@"discCount"] ?: @0;
    item[@"genre"] = track[@"genre"] ?: @"";
    item[@"composer"] = track[@"composer"] ?: @"";
    item[@"albumArtist"] = track[@"albumArtist"] ?: track[@"artist"] ?: @"";
    item[@"artistPID"] = item[@"artistPersistentID"] = groupID(@"artist:", item[@"artist"]);
    item[@"albumArtistPID"] = item[@"albumArtistPersistentID"] = groupID(@"artist:", item[@"albumArtist"]);
    item[@"albumPID"] = item[@"albumPersistentID"] = groupID(@"album:", [NSString stringWithFormat:@"%@:%@", item[@"albumArtist"] ?: @"", item[@"albumTitle"] ?: @""]);
    item[@"genrePID"] = item[@"genrePersistentID"] = groupID(@"genre:", item[@"genre"]);
    item[@"composerPID"] = item[@"composerPersistentID"] = groupID(@"composer:", item[@"composer"]);
    item[@"assetURL"] = [[NSURL fileURLWithPath:[@"/var/mobile/Media/Imported" stringByAppendingPathComponent:track[@"file"]]] absoluteString];
    return item;
}
id ONImportedProperty(uint64_t identifier, NSString *key) {
    NSDictionary *track = trackWithID(identifier);
    if ([key isEqualToString:@"_artworkBounds"]) {
        UIImage *image=ONImportedArtwork(identifier,CGSizeZero);
        return image ? @{@"x":@0,@"y":@0,@"width":@(image.size.width),@"height":@(image.size.height)} : nil;
    }
    return track ? record(track)[key] : nil;
}
NSDictionary *ONImportedQuery(int32_t kind, int32_t grouping, NSData *predicateData, int32_t fields) {
    NSArray *predicates = predicateData.length ? [NSPropertyListSerialization propertyListWithData:predicateData options:0 format:NULL error:NULL] : @[];
    if (![predicates isKindOfClass:NSArray.class]) return @{@"error":@"Invalid local media predicates"};
    NSMutableArray *items = [NSMutableArray new];
    for (NSDictionary *track in tracks()) {
        if (![track isKindOfClass:NSDictionary.class] || !ownedFile(track[@"file"])) continue;
        NSDictionary *item = record(track);
        BOOL include = kind != 3 && kind != 4 && kind != 5 && kind != 7;
        for (NSDictionary *filter in predicates) {
            id actual = item[filter[@"property"]];
            id expected = filter[@"value"];
            NSInteger comparison = [filter[@"comparison"] integerValue];
            BOOL match = [actual isEqual:expected];
            if (comparison == MPMediaPredicateComparisonContains && [actual isKindOfClass:NSString.class] && [expected isKindOfClass:NSString.class])
                match = [actual rangeOfString:expected options:NSCaseInsensitiveSearch | NSDiacriticInsensitiveSearch].location != NSNotFound;
            if (!match) { include = NO; break; }
        }
        if (include) [items addObject:item];
    }
    NSInteger group = grouping >= 0 ? grouping : (kind == 1 ? MPMediaGroupingAlbum : kind == 2 ? MPMediaGroupingArtist : kind == 6 ? MPMediaGroupingComposer : kind == 8 ? MPMediaGroupingGenre : MPMediaGroupingTitle);
    NSString *sortKey=group==MPMediaGroupingAlbum?@"albumTitle":group==MPMediaGroupingArtist||group==MPMediaGroupingAlbumArtist?@"artist":group==MPMediaGroupingComposer?@"composer":group==MPMediaGroupingGenre?@"genre":@"title";
    [items sortUsingComparator:^NSComparisonResult(NSDictionary *a, NSDictionary *b) {
        return [(a[sortKey] ?: @"") localizedStandardCompare:(b[sortKey] ?: @"")];
    }];
    NSMutableDictionary *result = [@{@"authorization":@3, @"grouping":@(group)} mutableCopy];
    if (fields & 1) {
        result[@"items"] = items;
        result[@"itemSections"] = items.count ? @[@{@"title":@"",@"location":@0,@"length":@(items.count)}] : @[];
    }
    if (fields & 2) {
        NSString *key = group == MPMediaGroupingAlbum ? @"albumPID" : group == MPMediaGroupingArtist ? @"artistPID" :
            group == MPMediaGroupingAlbumArtist ? @"albumArtistPID" : group == MPMediaGroupingComposer ? @"composerPID" :
            group == MPMediaGroupingGenre ? @"genrePID" : @"persistentID";
        NSMutableDictionary *groups = [NSMutableDictionary new];
        NSMutableArray *order = [NSMutableArray new];
        for (NSDictionary *item in items) {
            NSNumber *identifier = item[key];
            if (!groups[identifier]) { groups[identifier] = [NSMutableArray new]; [order addObject:identifier]; }
            [groups[identifier] addObject:item];
        }
        NSMutableArray *collections = [NSMutableArray new];
        for (NSNumber *identifier in order) {
            NSArray *members = groups[identifier];
            NSMutableDictionary *collection = [members.firstObject mutableCopy];
            collection[@"persistentID"] = identifier;
            collection[@"groupingType"] = @(group);
            collection[@"items"] = members;
            collection[@"playlist"] = @NO;
            [collections addObject:collection];
        }
        result[@"collections"] = collections;
        result[@"collectionSections"] = collections.count ? @[@{@"title":@"",@"location":@0,@"length":@(collections.count)}] : @[];
    }
    return result;
}
UIImage *ONImportedArtwork(uint64_t identifier, CGSize size) {
    NSURL *file = ownedFile(trackWithID(identifier)[@"artworkFile"]);
    if (!file) return nil;
    static NSCache<NSString *, UIImage *> *cache;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ cache = [NSCache new]; cache.totalCostLimit = 32 * 1024 * 1024; cache.countLimit = 32; });
    NSDate *modified = nil;
    [file getResourceValue:&modified forKey:NSURLContentModificationDateKey error:NULL];
    NSString *key = [NSString stringWithFormat:@"%@:%@", file.path, modified];
    UIImage *image = [cache objectForKey:key];
    if (!image) {
        image = [UIImage imageWithContentsOfFile:file.path];
        if (image) [cache setObject:image forKey:key cost:CGImageGetBytesPerRow(image.CGImage) * CGImageGetHeight(image.CGImage)];
    }
    if (!image || !(size.width > 0 && size.height > 0)) return image;
    CGFloat ratio = MIN(1, MIN(size.width / image.size.width, size.height / image.size.height));
    if (ratio >= 1) return image;
    CGSize output=CGSizeMake(image.size.width * ratio, image.size.height * ratio);
    UIGraphicsImageRendererFormat *format=[UIGraphicsImageRendererFormat defaultFormat];format.scale=1;
    UIGraphicsImageRenderer *renderer = [[UIGraphicsImageRenderer alloc] initWithSize:output format:format];
    return [renderer imageWithActions:^(UIGraphicsImageRendererContext *context) { [image drawInRect:(CGRect){CGPointZero,output}]; }];
}
NSDictionary *ONImportedLibrarySnapshot(void) {
    NSDictionary *catalog = [NSDictionary dictionaryWithContentsOfURL:[musicRoot() URLByAppendingPathComponent:@"catalog.plist"]];
    return @{@"authorization":@3, @"modified":[catalog[@"modified"] isKindOfClass:NSDate.class] ? catalog[@"modified"] : [NSDate dateWithTimeIntervalSince1970:0]};
}

@interface ONImportedPlayer : NSObject
@property(nonatomic,strong) AVPlayer *player;
@property(nonatomic,copy) NSArray<NSNumber *> *original;
@property(nonatomic,strong) NSMutableArray<NSNumber *> *queue;
@property NSInteger index;
@property NSInteger state;
@property NSInteger repeatMode;
@property NSInteger shuffleMode;
@property float volume;
@property(nonatomic,strong) id ended;
@property(nonatomic,strong) id periodic;
@property(nonatomic,strong) NSMutableArray *remoteTargets;
@property(nonatomic,strong) dispatch_source_t seeking;
@property NSInteger beforeSeek;
@property NSInteger kind;
- (NSDictionary *)current;
- (void)advance:(NSInteger)step;
- (void)updateNowPlaying;
- (void)enableRemote;
- (void)loadIndex:(NSInteger)index playing:(BOOL)playing;
- (void)stop;
@end
static __weak ONImportedPlayer *remoteOwner;
@implementation ONImportedPlayer
- (instancetype)init {
    if ((self = [super init])) {
        _player = [AVPlayer new]; _queue = [NSMutableArray new]; _original = @[];
        _index = NSNotFound; _volume = 1; _repeatMode = MPMusicRepeatModeNone; _shuffleMode = MPMusicShuffleModeOff;
        __weak ONImportedPlayer *weak = self;
        _ended = [NSNotificationCenter.defaultCenter addObserverForName:AVPlayerItemDidPlayToEndTimeNotification object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
            ONImportedPlayer *strong = weak;
            if (!strong || note.object != strong.player.currentItem) return;
            @synchronized(strong) {
                if (strong.repeatMode == MPMusicRepeatModeOne) { [strong.player seekToTime:kCMTimeZero]; [strong.player play]; }
                else [strong advance:1];
            }
        }];
        _periodic = [_player addPeriodicTimeObserverForInterval:CMTimeMake(1, 1) queue:dispatch_get_main_queue() usingBlock:^(CMTime time) { [weak updateNowPlaying]; }];
    }
    return self;
}
- (NSDictionary *)current { return self.index != NSNotFound && self.index < self.queue.count ? trackWithID(self.queue[self.index].unsignedLongLongValue) : nil; }
- (void)notify:(NSString *)name { [NSNotificationCenter.defaultCenter postNotificationName:name object:self]; }
- (void)updateNowPlaying {
    if (remoteOwner != self) return;
    NSDictionary *track = self.current;
    if (!track) return;
    double elapsed = CMTimeGetSeconds(self.player.currentTime);
    MPNowPlayingInfoCenter.defaultCenter.nowPlayingInfo = @{
        MPMediaItemPropertyTitle:track[@"title"] ?: @"", MPMediaItemPropertyArtist:track[@"artist"] ?: @"",
        MPMediaItemPropertyAlbumTitle:track[@"albumTitle"] ?: @"", MPMediaItemPropertyPlaybackDuration:track[@"playbackDuration"] ?: @0,
        MPNowPlayingInfoPropertyElapsedPlaybackTime:@(isfinite(elapsed) ? elapsed : 0),
        MPNowPlayingInfoPropertyPlaybackRate:@(self.state == MPMusicPlaybackStatePlaying ? 1 : 0)};
}
- (void)loadIndex:(NSInteger)index playing:(BOOL)playing {
    self.index = index;
    NSURL *url = ownedFile(self.current[@"file"]);
    [self.player replaceCurrentItemWithPlayerItem:url ? [AVPlayerItem playerItemWithURL:url] : nil];
    self.player.volume = self.volume;
    self.state = url ? (playing ? MPMusicPlaybackStatePlaying : MPMusicPlaybackStatePaused) : MPMusicPlaybackStateStopped;
    if (playing && url) [self.player play];
    [self updateNowPlaying];
    [self notify:MPMusicPlayerControllerNowPlayingItemDidChangeNotification];
    [self notify:MPMusicPlayerControllerPlaybackStateDidChangeNotification];
}
- (void)advance:(NSInteger)step {
    if (!self.queue.count) return;
    NSInteger next = self.index == NSNotFound ? 0 : self.index + step;
    if (next < 0 || next >= self.queue.count) {
        if (self.repeatMode == MPMusicRepeatModeAll) next = next < 0 ? self.queue.count - 1 : 0;
        else { [self loadIndex:NSNotFound playing:NO]; return; }
    }
    [self loadIndex:next playing:self.state == MPMusicPlaybackStatePlaying];
}
- (void)enableRemote {
    ONImportedPlayer *previous=remoteOwner;
    if(previous && previous!=self){
        for(NSArray *pair in previous.remoteTargets)[(MPRemoteCommand *)pair[0] removeTarget:pair[1]];
        previous.remoteTargets=nil;
    }
    remoteOwner=self;
    if (self.remoteTargets) return;
    self.remoteTargets = [NSMutableArray new];
    MPRemoteCommandCenter *center = MPRemoteCommandCenter.sharedCommandCenter;
    __weak ONImportedPlayer *weak = self;
    NSArray *commands = @[center.playCommand,center.pauseCommand,center.nextTrackCommand,center.previousTrackCommand,center.togglePlayPauseCommand,center.changePlaybackPositionCommand];
    for (NSUInteger i = 0; i < commands.count; i++) {
        MPRemoteCommand *command = commands[i];
        id token = [command addTargetWithHandler:^MPRemoteCommandHandlerStatus(MPRemoteCommandEvent *event) {
            ONImportedPlayer *strong = weak; if (!strong) return MPRemoteCommandHandlerStatusCommandFailed;
            int32_t action = i == 0 ? 0 : i == 1 ? 1 : i == 2 ? 3 : i == 3 ? 4 : i == 4 ? (strong.state == MPMusicPlaybackStatePlaying ? 1 : 0) : 6;
            double time = [event isKindOfClass:MPChangePlaybackPositionCommandEvent.class] ? [(MPChangePlaybackPositionCommandEvent *)event positionTime] : 0;
            return ONImportedPlayerCommand((int32_t)strong.kind,action,time,NULL,0) == 0 ? MPRemoteCommandHandlerStatusSuccess : MPRemoteCommandHandlerStatusCommandFailed;
        }];
        [self.remoteTargets addObject:@[command,token]];
    }
}
- (void)stop {
    if (self.seeking) { dispatch_source_cancel(self.seeking); self.seeking = nil; }
    [self.player pause]; [self.player replaceCurrentItemWithPlayerItem:nil];
    self.queue = [NSMutableArray new]; self.original = @[]; self.index = NSNotFound; self.state = 0;
    for (NSArray *pair in self.remoteTargets) [(MPRemoteCommand *)pair[0] removeTarget:pair[1]];
    self.remoteTargets = nil;
    MPNowPlayingInfoCenter.defaultCenter.nowPlayingInfo = nil;
}
- (void)dealloc {
    if (_ended) [NSNotificationCenter.defaultCenter removeObserver:_ended];
    if (_periodic) [_player removeTimeObserver:_periodic];
}
@end
static ONImportedPlayer *importedPlayer(int32_t kind) {
    static NSArray<ONImportedPlayer *> *values; static dispatch_once_t once;
    dispatch_once(&once,^{ values = @[[ONImportedPlayer new],[ONImportedPlayer new]];values[0].kind=0;values[1].kind=1; });
    return values[kind==1?1:0];
}
id ONImportedPlayerNotificationObject(int32_t kind) { return importedPlayer(kind); }
NSDictionary *ONImportedPlayerSnapshot(int32_t kind) {
    ONImportedPlayer *p = importedPlayer(kind);
    @synchronized(p) {
        double time = CMTimeGetSeconds(p.player.currentTime);
        NSMutableDictionary *result = [@{@"state":@(p.state),@"repeat":@(p.repeatMode),@"shuffle":@(p.shuffleMode),@"time":@(isfinite(time)?time:0),@"volume":@(p.volume),@"index":@(p.index)} mutableCopy];
        AVPlayerItem *item=p.player.currentItem;
        BOOL ready=item && item.status==AVPlayerItemStatusReadyToPlay;
        BOOL seekable=NO;
        for(NSValue *value in item.seekableTimeRanges){
            double duration=CMTimeGetSeconds(value.CMTimeRangeValue.duration);
            if(isfinite(duration)&&duration>0){seekable=YES;break;}
        }
        result[@"ready"]=@(ready);result[@"seekable"]=@(ready&&seekable);
        if (p.current) result[@"item"] = record(p.current);
        if (p.player.currentItem.error) result[@"error"] = p.player.currentItem.error.localizedDescription;
        return result;
    }
}
int32_t ONImportedPlayerCommand(int32_t kind, int32_t command, double value, const uint64_t *ids, uint32_t count) {
    ONImportedPlayer *p = importedPlayer(kind);
    @synchronized(p) {
        switch (command) {
            case 0: {
                if (!p.current) return -3;
                NSError *failure = nil;
                [AVAudioSession.sharedInstance setCategory:AVAudioSessionCategoryPlayback error:&failure];
                if (!failure) [AVAudioSession.sharedInstance setActive:YES error:&failure];
                if (failure) return -1;
                [p enableRemote]; [p.player play]; p.state = MPMusicPlaybackStatePlaying; break;
            }
            case 1:[p.player pause];p.state=MPMusicPlaybackStatePaused;break;
            case 2:[p.player pause];[p.player seekToTime:kCMTimeZero];p.state=MPMusicPlaybackStateStopped;break;
            case 3:[p advance:1];return 0;
            case 4:if(CMTimeGetSeconds(p.player.currentTime)>3)[p.player seekToTime:kCMTimeZero];else [p advance:-1];return 0;
            case 5:[p.player seekToTime:kCMTimeZero];break;
            case 6:if(!isfinite(value))return -4;[p.player seekToTime:CMTimeMakeWithSeconds(MAX(0,value),600) toleranceBefore:kCMTimeZero toleranceAfter:kCMTimeZero];break;
            case 7:p.repeatMode=(NSInteger)value;break;
            case 8:{
                NSNumber *current=p.current[@"persistentID"];p.shuffleMode=(NSInteger)value;p.queue=[p.original mutableCopy];
                if(p.shuffleMode>MPMusicShuffleModeOff)for(NSUInteger i=p.queue.count;i>1;i--)[p.queue exchangeObjectAtIndex:i-1 withObjectAtIndex:arc4random_uniform((uint32_t)i)];
                p.index=current?[p.queue indexOfObject:current]:NSNotFound;break;
            }
            case 9:p.volume=MIN(1,MAX(0,value));p.player.volume=p.volume;[p notify:MPMusicPlayerControllerVolumeDidChangeNotification];break;
            case 10:{
                NSMutableArray *queue=[NSMutableArray new];
                for(uint32_t i=0;i<count;i++){if(!trackWithID(ids[i]))return -3;[queue addObject:@(ids[i])];}
                p.original=[queue copy];p.queue=queue;[p loadIndex:queue.count?0:NSNotFound playing:NO];return 0;
            }
            case 11:{
                if(!count||!trackWithID(ids[0]))return -3;NSUInteger index=[p.queue indexOfObject:@(ids[0])];
                if(index==NSNotFound){p.original=@[@(ids[0])];p.queue=[p.original mutableCopy];index=0;}
                [p loadIndex:index playing:p.state==MPMusicPlaybackStatePlaying];return 0;
            }
            case 12:case 13:{
                if(p.seeking)dispatch_source_cancel(p.seeking);
                p.beforeSeek=p.state;[p.player pause];p.state=command==12?MPMusicPlaybackStateSeekingForward:MPMusicPlaybackStateSeekingBackward;
                p.seeking=dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER,0,0,dispatch_get_main_queue());
                dispatch_source_set_timer(p.seeking,DISPATCH_TIME_NOW,NSEC_PER_SEC/4,NSEC_PER_SEC/50);
                __weak ONImportedPlayer *weak=p;
                dispatch_source_set_event_handler(p.seeking,^{ONImportedPlayer *strong=weak;if(!strong)return;double t=CMTimeGetSeconds(strong.player.currentTime)+(command==12?1:-1);[strong.player seekToTime:CMTimeMakeWithSeconds(MAX(0,t),600)];});
                dispatch_resume(p.seeking);break;
            }
            case 14:if(p.seeking){dispatch_source_cancel(p.seeking);p.seeking=nil;}p.state=p.beforeSeek;if(p.state==MPMusicPlaybackStatePlaying)[p.player play];break;
            default:return -4;
        }
        [p updateNowPlaying];[p notify:MPMusicPlayerControllerPlaybackStateDidChangeNotification];
        return 0;
    }
}
void ONImportedEndGuest(void) { [importedPlayer(0) stop];[importedPlayer(1) stop]; }
