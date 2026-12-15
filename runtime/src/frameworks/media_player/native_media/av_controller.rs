/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Legacy private playback controllers share the public native audio queue.
use super::*;
use crate::frameworks::core_media::CMTime;

struct PlaybackContext {
    query: id,
    index: i32,
    start: bool,
    restart: bool,
    shuffle: i32,
    repeat: i32,
}
impl Default for PlaybackContext {
    fn default() -> Self {
        // Verified MPPlaybackContext initializer, including its signed
        // NSNotFound start index and private "use current mode" sentinels.
        Self { query: nil, index: i32::MAX, start: true, restart: false, shuffle: 1000, repeat: 3 }
    }
}
impl HostObject for PlaybackContext {}
#[derive(Default)]
struct PlaybackItem {
    media: id,
    metadata: id,
    feeder: id,
    identifier: id,
    index: u32,
    kind: i32,
    player_item: id,
}
impl HostObject for PlaybackItem {}
pub(super) fn notify(env: &mut Environment, player: id, name: &str) {
    let name = ns_string::from_rust_string(env, name.to_owned());
    let center: id = msg_class![env;NSNotificationCenter defaultCenter];
    () = msg![env;center postNotificationName:name object:player];
    release(env, name);
}
fn item(env: &mut Environment, player: id) -> id {
    let public: id = msg![env;player nowPlayingItem];
    let pid: u64 = msg![env;public persistentID];
    if pid == 0 {
        return nil;
    }
    let state = env.objc.borrow::<Player>(player);
    if state.av_pid == pid && state.av_item != nil {
        return state.av_item;
    }
    let feeder = env.objc.borrow::<Player>(player).feeder;
    let index: u32 = msg![env;feeder indexOfMediaItem:public];
    let candidate: id = msg![env;feeder itemForIndex:index];
    let wrapper = if candidate != nil {
        retain(env, candidate)
    } else {
        let metadata: id = msg_class![env;MPMediaLibraryPlaybackItemMetadata alloc];
        let metadata: id = msg![env;metadata initWithMediaItem:public];
        let wrapper: id = msg_class![env;MPAVItem alloc];
        let wrapper: id = msg![env;wrapper initWithPlaybackItemMetadata:metadata options:0u32];
        release(env, metadata);
        wrapper
    };
    let state = env.objc.borrow_mut::<Player>(player);
    let old = state.av_item;
    state.av_item = wrapper;
    state.av_pid = pid;
    let kind=state.kind;
    env.objc.borrow_mut::<PlaybackItem>(wrapper).kind=kind;
    release(env, old);
    wrapper
}
fn reload(env: &mut Environment, player: id, context: id, block: ConstVoidPtr) {
    let block = if block.is_null() {
        block
    } else {
        crate::libc::blocks::copy(env, block)
    };
    retain(env, context);
    let old = std::mem::replace(&mut env.objc.borrow_mut::<Player>(player).context, context);
    release(env, old);
    notify(
        env,
        player,
        "MPAVControllerWillReloadWithPlaybackContextNotification",
    );
    let query: id = msg![env;context query];
    let class: id = msg![env;context queueFeederClass];
    let feeder: id = msg![env;class new];
    () = msg![env;feeder setQuery:query];
    let state = env.objc.borrow_mut::<Player>(player);
    let old_feeder = std::mem::replace(&mut state.feeder, feeder);
    let old_item = std::mem::replace(&mut state.av_item, nil);
    state.av_pid = 0;
    release(env, old_item);
    release(env, old_feeder);
    let items: id = msg![env;query items];
    let collection: id = msg_class![env;MPMediaItemCollection collectionWithItems:items];
    () = msg![env;player setQueueWithItemCollection:collection];
    let count: u32 = msg![env;items count];
    let index: i32 = msg![env;context startIndex];
    if index >= 0 && (index as u32) < count {
        let media: id = msg![env;items objectAtIndex:(index as u32)];
        let pid: u64 = msg![env;media persistentID];
        command(env, player, 11, 0.0, &[pid]);
    }
    let start: bool = msg![env;context shouldStartPlayback];
    if start && count > 0 {
        () = msg![env;player play];
    }
    notify(
        env,
        player,
        "MPAVControllerDidReloadWithPlaybackContextNotification",
    );
    notify(env, player, "MPAVControllerContentsChangedNotification");
    notify(env, player, "MPAVControllerItemChangedNotification");
    if !block.is_null() {
        let failure = if count > 0 {
            nil
        } else {
            crate::frameworks::foundation::native_http::error(
                env,
                -1100,
                "No playable local items in the playback context",
            )
        };
        let address: u32 = env.mem.read(block.cast::<u32>() + 3);
        let _: () =
            GuestFunction::from_addr_with_thumb_bit(address).call_from_host(env, (block, failure));
        crate::libc::blocks::release_block(env, block);
    }
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation MPPlaybackContext:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<PlaybackContext>::default(),&mut env.mem)}
- (id)queueFeederClass{env.objc.get_known_class("MPQueueFeeder",&mut env.mem)}
- (bool)shouldStartPlayback{env.objc.borrow::<PlaybackContext>(this).start}
- (())setShouldStartPlayback:(bool)value{env.objc.borrow_mut::<PlaybackContext>(this).start=value;}
- (bool)shouldRestartPlayback{env.objc.borrow::<PlaybackContext>(this).restart}
- (())setShouldRestartPlayback:(bool)value{env.objc.borrow_mut::<PlaybackContext>(this).restart=value;}
- (i32)shuffleType{env.objc.borrow::<PlaybackContext>(this).shuffle}
- (())setShuffleType:(i32)value{env.objc.borrow_mut::<PlaybackContext>(this).shuffle=value;}
- (i32)repeatType{env.objc.borrow::<PlaybackContext>(this).repeat}
- (())setRepeatType:(i32)value{env.objc.borrow_mut::<PlaybackContext>(this).repeat=value;}
- (id)query{env.objc.borrow::<PlaybackContext>(this).query}
- (i32)startIndex{env.objc.borrow::<PlaybackContext>(this).index}
- (())setStartIndex:(i32)value{env.objc.borrow_mut::<PlaybackContext>(this).index=value;}
- (())dealloc{let query=env.objc.borrow::<PlaybackContext>(this).query;release(env,query);env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation MPQueryPlaybackContext:MPPlaybackContext
- (id)queueFeederClass{env.objc.get_known_class("MPMediaQueryQueueFeeder",&mut env.mem)}
- (id)initWithQuery:(id)query{retain(env,query);let old=std::mem::replace(&mut env.objc.borrow_mut::<PlaybackContext>(this).query,query);release(env,old);this}
@end
@implementation MPAVItem:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<PlaybackItem>::default(),&mut env.mem)}
- (id)initWithPlaybackItemMetadata:(id)metadata options:(u32)_options {
    let media:id=msg![env;metadata mediaItem];retain(env,media);retain(env,metadata);
    let h=env.objc.borrow_mut::<PlaybackItem>(this);let(m,d)=(h.media,h.metadata);
    h.media=media;h.metadata=metadata;release(env,m);release(env,d);this
}
- (id)playbackItemMetadata{env.objc.borrow::<PlaybackItem>(this).metadata}
- (id)feeder{env.objc.borrow::<PlaybackItem>(this).feeder}
- (())setFeeder:(id)feeder{retain(env,feeder);let old=std::mem::replace(&mut env.objc.borrow_mut::<PlaybackItem>(this).feeder,feeder);release(env,old);}
- (id)queueIdentifier{env.objc.borrow::<PlaybackItem>(this).identifier}
- (())setQueueIdentifier:(id)identifier{retain(env,identifier);let old=std::mem::replace(&mut env.objc.borrow_mut::<PlaybackItem>(this).identifier,identifier);release(env,old);}
- (u32)indexInQueueFeeder{env.objc.borrow::<PlaybackItem>(this).index}
- (())setIndexInQueueFeeder:(u32)index{env.objc.borrow_mut::<PlaybackItem>(this).index=index;}
- (id)mediaItem{env.objc.borrow::<PlaybackItem>(this).media}
- (id)title{let m=env.objc.borrow::<PlaybackItem>(this).media;msg![env;m title]}
- (id)artist{let m=env.objc.borrow::<PlaybackItem>(this).media;msg![env;m artist]}
- (id)albumTitle{let m=env.objc.borrow::<PlaybackItem>(this).media;msg![env;m albumTitle]}
- (id)albumArtist{let m=env.objc.borrow::<PlaybackItem>(this).media;msg![env;m albumArtist]}
- (id)mainTitle {msg![env;this title]}
- (id)album {msg![env;this albumTitle]}
- (id)assetURL{let m=env.objc.borrow::<PlaybackItem>(this).media;msg![env;m assetURL]}
- (id)artworkCatalogForPlaybackTime:(f64)_time{let media=env.objc.borrow::<PlaybackItem>(this).media;super::artwork_catalog::for_media(env,media)}
- (bool)supportsSettingCurrentTime{let duration:f64=msg![env;this durationIfAvailable];let url:id=msg![env;this assetURL];duration.is_finite()&&duration>0.0&&url!=nil}
- (bool)isAssetLoaded{let h=env.objc.borrow::<PlaybackItem>(this);let(media,kind)=(h.media,h.kind);let value=super::playback_time::snapshot(env,media,kind);super::playback_time::boolean(value.as_ref(),"ready")}
- (f64)currentTimeDisplayOverride{0.0}
- (f64)currentTime{let h=env.objc.borrow::<PlaybackItem>(this);let(media,kind)=(h.media,h.kind);let value=super::playback_time::snapshot(env,media,kind);super::playback_time::seconds(value.as_ref())}
- (id)playerItem{let h=env.objc.borrow::<PlaybackItem>(this);let(media,kind,existing)=(h.media,h.kind,h.player_item);if existing!=nil{return existing;}let item=super::playback_time::native_item(env,media,kind);env.objc.borrow_mut::<PlaybackItem>(this).player_item=item;item}
- (CMTime)duration {
    #[cfg(target_vendor="apple")]
    {let seconds:f64=msg![env;this durationIfAvailable];crate::frameworks::core_media::from_seconds(seconds,60000)}
    #[cfg(not(target_vendor="apple"))]
    {CMTime{value:0,timescale:0,flags:0,epoch:0}}
}
- (f64)durationIfAvailable {let m=env.objc.borrow::<PlaybackItem>(this).media;msg![env;m playbackDuration]}
- (u32)type {
    let m=env.objc.borrow::<PlaybackItem>(this).media;
    let media_type:u32=msg![env;m mediaType];let cloud:bool=msg![env;m isCloudItem];
    let content=MPMediaPlaybackItemContentTypeFromMPMediaInformation(env,media_type,cloud) as u32;
    MPMediaPlaybackItemContentTypeToMPAVItemType(env,content) as u32
}
- (bool)isAd {false}
- (u64)persistentID{let m=env.objc.borrow::<PlaybackItem>(this).media;msg![env;m persistentID]}
- (bool)isRadioItem{false}
- (bool)isExplicit{false}
- (bool)isLocal{let m=env.objc.borrow::<PlaybackItem>(this).media;let cloud:bool=msg![env;m isCloudItem];!cloud}
- (id)valueForProperty:(id)key{let m=env.objc.borrow::<PlaybackItem>(this).media;msg![env;m valueForProperty:key]}
- (())dealloc{let h=env.objc.borrow::<PlaybackItem>(this);let(m,d,f,i,p)=(h.media,h.metadata,h.feeder,h.identifier,h.player_item);release(env,m);release(env,d);release(env,f);release(env,i);release(env,p);env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation MPStoreAVItem:MPAVItem
@end
@implementation MPMediaQueryNowPlayingItem:MPStoreAVItem
@end
@implementation MPAVController:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {
    let result=env.objc.alloc_object(this,Box::<Player>::default(),&mut env.mem);
    let slot=env.mem.alloc_and_write(nil);
    crate::objc::weak::objc_initWeak(env,slot,result);
    env.framework_state.media_player.native_media.av_players.push(slot);
    generate(env,result,true,false);
    result
}
- (())play{command(env,this,0,0.0,&[]);}
- (())pause{command(env,this,1,0.0,&[]);}
- (())stop{command(env,this,2,0.0,&[]);}
- (())skipToNextItem{command(env,this,3,0.0,&[]);}
- (())skipToPreviousItem{command(env,this,4,0.0,&[]);}
- (i32)playbackState{player_number(env,this,"state") as i32}
- (i32)state{
    // Original MPAVController _rateDidChange: sets 2 for a positive rate,
    // 1 when pausing. _seeklessStateForState: independently confirms 1/2.
    // beginSeek: uses 4 | (signedDirection >> 31), i.e. forward=4,
    // backward=5; its third state (3) is scrubbing. Public player states
    // 3/4 mean forward/backward respectively, not the private state values.
    match player_number(env,this,"state") as i32{1=>2,2=>1,3=>4,4=>5,_=>0}
}
- (bool)shouldDisplayAsPlaying{msg![env;this isPlaying]}
- (f32)_playerRate{let state:i32=msg![env;this playbackState];if state==1{1.0}else{0.0}}
- (i32)repeatMode{player_number(env,this,"repeat") as i32}
- (i32)shuffleMode{player_number(env,this,"shuffle") as i32}
- (f32)volume{player_number(env,this,"volume") as f32}
- (f64)currentPlaybackTime{player_number(env,this,"time")}
- (u32)indexOfNowPlayingItem{player_number(env,this,"index") as u32}
- (())setRepeatMode:(i32)value{command(env,this,7,value as f64,&[]);}
- (())setShuffleMode:(i32)value{command(env,this,8,value as f64,&[]);}
- (())setVolume:(f32)value{command(env,this,9,value as f64,&[]);}
- (())setCurrentPlaybackTime:(f64)value{command(env,this,6,value,&[]);}
- (id)nowPlayingItem {
    if let Some(v)=player_snapshot(env,this){
        if let Some(record)=v.as_dictionary().and_then(|r|r.get("item")).and_then(Value::as_dictionary){
            let result=entity(env,record,"MPMediaItem");return autorelease(env,result);
        }
    }
    nil
}
- (())setQueueWithItemCollection:(id)collection {
    let items:id=msg![env;collection items];let count:u32=msg![env;items count];
    let mut ids=Vec::new();
    for i in 0..count{let m:id=msg![env;items objectAtIndex:i];ids.push(integer(env,m,"persistentID"));}
    command(env,this,10,0.0,&ids);
}
- (id)currentItem{item(env,this)}
- (id)feeder{env.objc.borrow::<Player>(this).feeder}
- (id)playbackContext{env.objc.borrow::<Player>(this).context}
- (id)currentMediaQuery{let c=env.objc.borrow::<Player>(this).context;msg![env;c query]}
- (bool)isPlaying{let state:i32=msg![env;this playbackState];state==1}
- (bool)isPaused{let state:i32=msg![env;this playbackState];state==2}
- (bool)isCurrentItemReady{item(env,this)!=nil}
- (bool)canSeekForwards{let value=player_snapshot(env,this);super::playback_time::boolean(value.as_ref(),"seekable")}
- (bool)canSeekBackwards{msg![env;this canSeekForwards]}
- (id)addPeriodicTimeObserverForInterval:(f64)interval usingBlock:(ConstVoidPtr)block{super::playback_time::add(env,this,interval,block)}
- (())removeTimeObserver:(id)observer{super::playback_time::remove(env,this,observer);}
- (f64)currentTime{msg![env;this currentPlaybackTime]}
- (())setCurrentTime:(f64)value{()=msg![env;this setCurrentPlaybackTime:value];}
- (())setCurrentTime:(f64)value options:(id)_options{()=msg![env;this setCurrentPlaybackTime:value];}
- (f64)durationOfCurrentItemIfAvailable{let i=item(env,this);msg![env;i durationIfAvailable]}
- (f64)playableDurationOfCurrentItemIfAvailable{let i=item(env,this);msg![env;i durationIfAvailable]}
- (())beginPlayback{()=msg![env;this play];}
- (())beginPlaybackWithCoordinator:(id)_coordinator{()=msg![env;this play];notify(env,this,"MPAVControllerPlaybackStateChangedNotification");}
- (())beginOrTogglePlayback{let playing:bool=msg![env;this isPlaying];if playing{()=msg![env;this pause];}else{()=msg![env;this play];}}
- (())togglePlaybackWithOptions:(u32)options{let playing:bool=msg![env;this isPlaying];if playing{()=msg![env;this pause];}else{()=msg![env;this playWithOptions:options];}}
- (())endPlayback{()=msg![env;this stop];}
- (())pauseWithFadeOut:(bool)_fade{()=msg![env;this pause];}
- (())playWithOptions:(u32)_options{()=msg![env;this play];}
- (())reloadWithPlaybackContext:(id)context{reload(env,this,context,ConstVoidPtr::null());}
- (())reloadWithPlaybackContext:(id)context completionHandler:(ConstVoidPtr)block{reload(env,this,context,block);}
- (i32)shuffleType{msg![env;this shuffleMode]}
- (i32)repeatType{msg![env;this repeatMode]}
- (())setShuffleType:(i32)value{()=msg![env;this setShuffleMode:value];}
- (())setRepeatType:(i32)value{()=msg![env;this setRepeatMode:value];}
- (u32)currentPlaylistIndex{msg![env;this indexOfNowPlayingItem]}
- (())dealloc{let h=env.objc.borrow::<Player>(this);let(c,i,f)=(h.context,h.av_item,h.feeder);release(env,c);release(env,i);release(env,f);env.objc.dealloc_object(this,&mut env.mem);}
@end
};
