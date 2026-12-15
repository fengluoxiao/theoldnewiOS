/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Legacy queue identity and metadata over the actual local media collection.
use super::*;

#[derive(Default)]
struct Feeder { query: id, items: id, revision: u64 }
impl HostObject for Feeder {}
#[derive(Default)]
struct Identifier { media: id, repeat: u32, revision: u64 }
impl HostObject for Identifier {}

fn set_items(env: &mut Environment, this: id, items: id) {
    let items: id = msg![env;items copy];
    let state = &mut env.framework_state.media_player.native_media;
    state.queue_revision = state.queue_revision.wrapping_add(1);
    let revision = state.queue_revision;
    let h = env.objc.borrow_mut::<Feeder>(this);
    let old = std::mem::replace(&mut h.items, items);
    h.revision = revision;
    release(env, old);
}
fn media_at(env: &mut Environment, this: id, index: u32) -> id {
    let items = env.objc.borrow::<Feeder>(this).items;
    let count: u32 = msg![env;items count];
    if index < count { msg![env;items objectAtIndex:index] } else { nil }
}
fn identifier_at(env: &mut Environment, this: id, index: u32) -> id {
    let media = media_at(env, this, index);
    if media == nil { return nil; }
    let pid: u64 = msg![env;media persistentID];
    let mut repeat = 0u32;
    for i in 0..index {
        let previous = media_at(env, this, i);
        let previous_pid: u64 = msg![env;previous persistentID];
        if previous_pid == pid { repeat += 1; }
    }
    let revision = env.objc.borrow::<Feeder>(this).revision;
    let result: id = msg_class![env;MPMediaQueryQueueFeederItemIdentifier alloc];
    let result: id = msg![env;result initWithMediaItem:media repeatIndex:repeat feederRevisionID:revision];
    autorelease(env, result)
}
fn index_of(env: &mut Environment, this: id, identifier: id) -> u32 {
    let class = env.objc.get_known_class("MPMediaQueryQueueFeederItemIdentifier", &mut env.mem);
    let valid: bool = msg![env;identifier isKindOfClass:class];
    if !valid { return i32::MAX as u32; }
    let h = env.objc.borrow::<Identifier>(identifier);
    let (media, repeat, revision) = (h.media, h.repeat, h.revision);
    if env.objc.borrow::<Feeder>(this).revision != revision { return i32::MAX as u32; }
    let pid: u64 = msg![env;media persistentID];
    let count: u32 = msg![env;this itemCount];
    let mut occurrence = 0u32;
    for i in 0..count {
        let candidate = media_at(env, this, i);
        let candidate_pid: u64 = msg![env;candidate persistentID];
        if candidate_pid == pid {
            if occurrence == repeat { return i; }
            occurrence += 1;
        }
    }
    i32::MAX as u32
}
fn item_for(env: &mut Environment, this: id, identifier: id) -> id {
    let index = index_of(env, this, identifier);
    if index == i32::MAX as u32 { return nil; }
    let media = media_at(env, this, index);
    let feeder_class: id = msg![env;this class];
    let class: id = msg![env;feeder_class playbackItemMetadataClass];
    let metadata: id = msg![env;class alloc];
    let metadata: id = msg![env;metadata initWithMediaItem:media];
    let class: id = msg![env;this itemClass];
    let item: id = msg![env;class alloc];
    let item: id = msg![env;item initWithPlaybackItemMetadata:metadata options:0u32];
    release(env, metadata);
    () = msg![env;item setFeeder:this];
    () = msg![env;item setQueueIdentifier:identifier];
    () = msg![env;item setIndexInQueueFeeder:index];
    autorelease(env, item)
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation MPQueueFeeder:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Feeder>::default(),&mut env.mem)}
+ (id)playbackItemMetadataClass {env.objc.get_known_class("MPMediaLibraryPlaybackItemMetadata",&mut env.mem)}
- (u32)itemCount {let items=env.objc.borrow::<Feeder>(this).items;msg![env;items count]}
- (super::super::remote_commands::SkipLimit)skipLimit {Default::default()}
- (bool)hasItemForIndex:(u32)index {media_at(env,this,index)!=nil}
- (bool)hasValidItemAtIndex:(u32)index {media_at(env,this,index)!=nil}
- (id)mediaItemAtIndex:(u32)index {media_at(env,this,index)}
- (id)identifierAtIndex:(u32)index {identifier_at(env,this,index)}
- (u32)indexOfItemWithIdentifier:(id)identifier {index_of(env,this,identifier)}
- (u32)indexOfMediaItem:(id)media {
    let pid:u64=msg![env;media persistentID];let count:u32=msg![env;this itemCount];
    for index in 0..count{let item=media_at(env,this,index);let value:u64=msg![env;item persistentID];if value==pid{return index;}}
    i32::MAX as u32
}
- (id)itemForIdentifier:(id)identifier {item_for(env,this,identifier)}
- (id)metadataItemForIdentifier:(id)identifier {item_for(env,this,identifier)}
- (id)itemForIndex:(u32)index {let identifier=identifier_at(env,this,index);item_for(env,this,identifier)}
- (id)itemClass {env.objc.get_known_class("MPAVItem",&mut env.mem)}
- (())dealloc {let h=env.objc.borrow::<Feeder>(this);let(q,i)=(h.query,h.items);release(env,q);release(env,i);env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation MPMediaQueryQueueFeeder:MPQueueFeeder
- (id)query {env.objc.borrow::<Feeder>(this).query}
- (())setQuery:(id)query {
    let query:id=msg![env;query copy];
    let old=std::mem::replace(&mut env.objc.borrow_mut::<Feeder>(this).query,query);
    release(env,old);let items:id=msg![env;query items];set_items(env,this,items);
}
- (id)itemClass {env.objc.get_known_class("MPMediaQueryNowPlayingItem",&mut env.mem)}
@end
@implementation MPMediaQueryQueueFeederItemIdentifier:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Identifier>::default(),&mut env.mem)}
- (id)initWithMediaItem:(id)media repeatIndex:(u32)repeat feederRevisionID:(u64)revision {
    retain(env,media);let h=env.objc.borrow_mut::<Identifier>(this);
    let old=std::mem::replace(&mut h.media,media);h.repeat=repeat;h.revision=revision;release(env,old);this
}
- (id)mediaItem {env.objc.borrow::<Identifier>(this).media}
- (u32)repeatIndex {env.objc.borrow::<Identifier>(this).repeat}
- (u64)feederRevisionID {env.objc.borrow::<Identifier>(this).revision}
- (id)copyWithZone:(NSZonePtr)_zone {retain(env,this)}
- (u32)hash {let h=env.objc.borrow::<Identifier>(this);let(m,r,v)=(h.media,h.repeat,h.revision);let pid:u64=msg![env;m persistentID];pid as u32^r^v as u32}
- (bool)isEqual:(id)other {
    if this==other{return true;}
    let class=env.objc.get_known_class("MPMediaQueryQueueFeederItemIdentifier",&mut env.mem);
    let valid:bool=msg![env;other isKindOfClass:class];if !valid{return false;}
    let a=env.objc.borrow::<Identifier>(this);let(am,ar,av)=(a.media,a.repeat,a.revision);
    let b=env.objc.borrow::<Identifier>(other);let(bm,br,bv)=(b.media,b.repeat,b.revision);
    let ap:u64=msg![env;am persistentID];let bp:u64=msg![env;bm persistentID];ap==bp&&ar==br&&av==bv
}
- (())dealloc {let media=env.objc.borrow::<Identifier>(this).media;release(env,media);env.objc.dealloc_object(this,&mut env.mem);}
@end
};
