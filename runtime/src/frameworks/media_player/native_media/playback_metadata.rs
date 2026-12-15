/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Playback labels preserve the media item's actual property values.
use super::*;
#[derive(Default)]
struct Metadata { media: id }
impl HostObject for Metadata {}
fn property(env: &mut Environment, this: id, key: &'static str) -> id {
    let media=env.objc.borrow::<Metadata>(this).media;
    if media==nil{return nil;}
    let key=ns_string::get_static_str(env,key);
    msg![env;media valueForProperty:key]
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation MPMediaPlaybackItemMetadata:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Metadata>::default(),&mut env.mem)}
- (id)mediaItem {env.objc.borrow::<Metadata>(this).media}
- (id)contentTitle {property(env,this,"title")}
- (id)artistName {property(env,this,"artist")}
- (id)albumTitle {property(env,this,"albumTitle")}
- (id)albumArtistName {property(env,this,"albumArtist")}
- (id)composerName {property(env,this,"composer")}
- (id)genreTitle {property(env,this,"genre")}
- (f64)expectedDuration {let n=property(env,this,"playbackDuration");msg![env;n doubleValue]}
- (u32)contentType {let n=property(env,this,"mediaType");let kind:u32=msg![env;n unsignedIntValue];let n=property(env,this,"isCloudItem");let cloud:bool=msg![env;n boolValue];MPMediaPlaybackItemContentTypeFromMPMediaInformation(env,kind,cloud) as u32}
- (i64)mediaLibraryPersistentID {let media=env.objc.borrow::<Metadata>(this).media;let pid:u64=msg![env;media persistentID];pid as i64}
- (bool)isExplicitTrack {let n=property(env,this,"isExplicit");msg![env;n boolValue]}
- (())dealloc {let media=env.objc.borrow::<Metadata>(this).media;release(env,media);env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation MPMediaLibraryPlaybackItemMetadata:MPMediaPlaybackItemMetadata
- (id)initWithMediaItem:(id)media {()=msg![env;this setMediaItem:media];this}
- (())setMediaItem:(id)media {retain(env,media);let old=std::mem::replace(&mut env.objc.borrow_mut::<Metadata>(this).media,media);release(env,old);}
@end
};
