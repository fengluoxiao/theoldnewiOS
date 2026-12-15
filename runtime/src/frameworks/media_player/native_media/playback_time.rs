/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Real native queue time and readiness, including the legacy double-valued
//! periodic observer ABI (which differs from AVPlayer's CMTime block ABI).
use super::*;
use crate::frameworks::core_media::CMTime;
use crate::frameworks::avfoundation::av_player::AVPlayerItemHostObject;
use crate::objc::{impl_HostObject_with_superclass,msg_super};
use std::time::{Duration,Instant};

pub(super) fn snapshot(env:&mut Environment,media:id,kind:i32)->Option<Value>{
    let player=shared(env,Some(kind));let value=player_snapshot(env,player)?;
    let pid:u64=msg![env;media persistentID];
    let current=value.as_dictionary()?.get("item")?.as_dictionary()?.get("persistentID")?.as_unsigned_integer()?;
    (current==pid).then_some(value)
}
pub(super) fn boolean(value:Option<&Value>,key:&str)->bool{value.and_then(Value::as_dictionary).and_then(|v|v.get(key)).and_then(Value::as_boolean).unwrap_or(false)}
pub(super) fn seconds(value:Option<&Value>)->f64{value.and_then(Value::as_dictionary).and_then(|v|v.get("time")).and_then(Value::as_real).unwrap_or(0.0)}
fn time(seconds:f64)->CMTime{
    #[cfg(target_vendor="apple")]
    {crate::frameworks::core_media::from_seconds(seconds,60000)}
    #[cfg(not(target_vendor="apple"))]
    {let _=seconds;CMTime{value:0,timescale:0,flags:0,epoch:0}}
}
#[derive(Default)]
struct NativeItem {superclass:AVPlayerItemHostObject,media:id,kind:i32}
impl_HostObject_with_superclass!(NativeItem);
pub(super) fn native_item(env:&mut Environment,media:id,kind:i32)->id{
    let item:id=msg_class![env;ONNativeMediaPlayerItem new];retain(env,media);
    let h=env.objc.borrow_mut::<NativeItem>(item);h.media=media;h.kind=kind;item
}
struct Observer {player:MutPtr<id>,block:ConstVoidPtr,interval:Duration,due:Instant,last:Option<f64>}
impl Default for Observer{fn default()->Self{Self{player:MutPtr::null(),block:ConstVoidPtr::null(),interval:Duration::ZERO,due:Instant::now(),last:None}}}
impl HostObject for Observer{}
pub(super) fn add(env:&mut Environment,player:id,interval:f64,block:ConstVoidPtr)->id{
    if block.is_null()||!interval.is_finite()||interval<0.0{return nil;}
    let Some(interval)=Duration::try_from_secs_f64(interval.max(1.0/60.0)).ok()else{return nil;};
    let block=crate::libc::blocks::copy(env,block);let slot=env.mem.alloc_and_write(nil);crate::objc::weak::objc_initWeak(env,slot,player);
    let class=env.objc.get_known_class("ONMediaTimeObserver",&mut env.mem);
    let observer=env.objc.alloc_object(class,Box::new(Observer{player:slot,block,interval,due:Instant::now(),last:None}),&mut env.mem);
    env.framework_state.media_player.native_media.time_observers.push(observer);
    claim(env);retain(env,observer);autorelease(env,observer)
}
pub(super) fn remove(env:&mut Environment,player:id,observer:id){
    let state=&mut env.framework_state.media_player.native_media;
    let Some(index)=state.time_observers.iter().position(|&v|v==observer)else{return;};
    let slot=env.objc.borrow::<Observer>(observer).player;
    if env.mem.read(slot)!=player{return;}
    env.framework_state.media_player.native_media.time_observers.remove(index);release(env,observer);
}
pub(super) fn pump(env:&mut Environment){
    if env.current_thread!=0 || env.framework_state.media_player.native_media.pumping_time{return;}
    env.framework_state.media_player.native_media.pumping_time=true;
    let observers=env.framework_state.media_player.native_media.time_observers.clone();
    for &observer in &observers{retain(env,observer);}
    for observer in observers{
        if env.framework_state.media_player.native_media.time_observers.contains(&observer){
            let h=env.objc.borrow::<Observer>(observer);let(slot,due,interval)=(h.player,h.due,h.interval);
            let player=crate::objc::weak::objc_loadWeakRetained(env,slot);
            if player==nil{
                // The state owns tokens only while their player is alive.
                env.framework_state.media_player.native_media.time_observers.retain(|&v|v!=observer);release(env,observer);
            }else{
                if due<=Instant::now(){
                    let value=player_number(env,player,"time");
                    let h=env.objc.borrow_mut::<Observer>(observer);h.due=Instant::now().checked_add(interval).unwrap_or_else(Instant::now);
                    if h.last!=Some(value){h.last=Some(value);let block=h.block;let block=crate::libc::blocks::copy(env,block);
                        let invoke:u32=env.mem.read(block.cast::<u32>()+3);let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,value));
                        crate::libc::blocks::release_block(env,block);
                    }
                }
                release(env,player);
            }
        }
        release(env,observer);
    }
    env.framework_state.media_player.native_media.pumping_time=false;
}
pub(crate) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation ONNativeMediaPlayerItem:AVPlayerItem
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<NativeItem>::default(),&mut env.mem)}
- (CMTime)currentTime{let h=env.objc.borrow::<NativeItem>(this);let(media,kind)=(h.media,h.kind);let value=snapshot(env,media,kind);time(seconds(value.as_ref()))}
- (CMTime)duration{let media=env.objc.borrow::<NativeItem>(this).media;let value:f64=msg![env;media playbackDuration];time(value)}
- (i32)status{let h=env.objc.borrow::<NativeItem>(this);let(media,kind)=(h.media,h.kind);let value=snapshot(env,media,kind);if boolean(value.as_ref(),"ready"){1}else if value.as_ref().and_then(Value::as_dictionary).is_some_and(|v|v.contains_key("error")){-1}else{0}}
- (bool)canSeekForward{let h=env.objc.borrow::<NativeItem>(this);let(media,kind)=(h.media,h.kind);let value=snapshot(env,media,kind);boolean(value.as_ref(),"seekable")}
- (bool)canSeekBackward{msg![env;this canSeekForward]}
- (())dealloc{let media=env.objc.borrow::<NativeItem>(this).media;release(env,media);()=msg_super![env;this dealloc];}
@end
@implementation ONMediaTimeObserver:NSObject
- (())dealloc{let h=env.objc.borrow::<Observer>(this);let(slot,block)=(h.player,h.block);crate::objc::weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());crate::libc::blocks::release_block(env,block);env.objc.dealloc_object(this,&mut env.mem);}
@end
};
