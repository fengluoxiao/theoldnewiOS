/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Guest command registration and dispatch, shared by public MediaPlayer and
//! MediaRemote command-info consumers. No application UI is synthesized here.
use crate::abi::{CallFromHost, GuestArg, GuestFunction};
use crate::dyld::{export_c_func, FunctionExports, HostConstant, HostDylib};
use crate::frameworks::foundation::{ns_array, ns_string};
use crate::mem::{ConstVoidPtr, MutPtr};
use crate::objc::{autorelease, id, msg, msg_class, msg_send, nil, objc_classes,
                  release, retain, ClassExports, HostObject, NSZonePtr, SEL};
use crate::Environment;
use std::collections::BTreeMap;

#[derive(Default)]
pub(crate) struct State { center: id, dirty: bool }
#[derive(Default)]
struct Center { commands: BTreeMap<u32,id> }
impl HostObject for Center {}
#[derive(Clone,Copy)]
enum Target { Selector(MutPtr<id>,SEL), Block(ConstVoidPtr,id) }
#[repr(C,packed(4))]
#[derive(Clone,Copy,Default,Debug)]
pub(crate) struct SkipLimit { available:i32, frequency:i32, interval:f64 }
unsafe impl crate::mem::SafeRead for SkipLimit {}
crate::abi::impl_GuestRet_for_large_struct!(SkipLimit);
impl GuestArg for SkipLimit {
    const REG_COUNT:usize=4;
    fn from_regs(r:&[u32])->Self {Self{available:i32::from_regs(&r[0..1]),frequency:i32::from_regs(&r[1..2]),interval:f64::from_regs(&r[2..4])}}
    fn to_regs(self,r:&mut[u32]) {self.available.to_regs(&mut r[0..1]);self.frequency.to_regs(&mut r[1..2]);self.interval.to_regs(&mut r[2..4]);}
}
struct Command { code: u32, enabled: bool, targets: Vec<Target>, options: id, skip_limit:SkipLimit }
impl Default for Command {
    fn default()->Self {Self{code:0,enabled:true,targets:Vec::new(),options:nil,skip_limit:Default::default()}}
}
impl HostObject for Command {}
#[derive(Default)]
struct Info { code: u32, enabled: bool, options: id }
impl HostObject for Info {}
struct Event { command: id, code:u32, options:id, timestamp:f64 }
impl Default for Event {
    fn default()->Self {Self{command:nil,code:0,options:nil,timestamp:0.0}}
}
impl HostObject for Event {}

fn shared(env:&mut Environment)->id {
    let center=env.framework_state.media_player.remote_commands.center;
    if center!=nil {return center;}
    let center:id=msg_class![env;MPRemoteCommandCenter new];
    env.framework_state.media_player.remote_commands.center=center;
    center
}
fn command(env:&mut Environment,center:id,code:u32,class:&str)->id {
    if let Some(&command)=env.objc.borrow::<Center>(center).commands.get(&code){return command;}
    let cls=env.objc.get_known_class(class,&mut env.mem);
    let value:id=msg![env;cls alloc];
    let value:id=msg![env;value initWithMediaRemoteCommandType:code];
    env.objc.borrow_mut::<Center>(center).commands.insert(code,value);
    value
}
fn changed(env:&mut Environment) {env.framework_state.media_player.remote_commands.dirty=true;}
pub(crate) fn pump(env:&mut Environment) {
    if !std::mem::take(&mut env.framework_state.media_player.remote_commands.dirty){return;}
    let name=ns_string::get_static_str(env,"kMRMediaRemoteSupportedCommandsDidChangeNotification");
    let center:id=msg_class![env;NSNotificationCenter defaultCenter];
    ()=msg![env;center postNotificationName:name object:nil];
}
fn alive(env:&Environment,target:Target)->bool {
    match target {Target::Selector(slot,_)=>env.mem.read(slot)!=nil,Target::Block(_,_)=>true}
}
fn has_targets(env:&Environment,this:id)->bool {
    env.objc.borrow::<Command>(this).targets.iter().any(|&t|alive(env,t))
}
fn dispose_target(env:&mut Environment,target:Target) {
    match target {
        Target::Selector(slot,_)=>{crate::objc::weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());}
        Target::Block(block,token)=>{crate::libc::blocks::release_block(env,block);release(env,token);}
    }
}
fn add_target(env:&mut Environment,this:id,target:id,action:SEL) {
    if target==nil {return;}
    let exists=env.objc.borrow::<Command>(this).targets.iter().any(|&t|match t {
        Target::Selector(slot,sel)=>sel==action&&env.mem.read(slot)==target,_=>false,
    });
    if exists{return;}
    let slot=env.mem.alloc_and_write(nil);
    crate::objc::weak::objc_initWeak(env,slot,target);
    env.objc.borrow_mut::<Command>(this).targets.push(Target::Selector(slot,action));
    changed(env);
}
fn remove_target(env:&mut Environment,this:id,target:id,action:Option<SEL>) {
    let targets=std::mem::take(&mut env.objc.borrow_mut::<Command>(this).targets);
    let mut keep=Vec::new();
    for entry in targets {
        let matches=match entry {
            Target::Selector(slot,sel)=>(target==nil||env.mem.read(slot)==target)&&action.is_none_or(|a|a==sel),
            Target::Block(_,token)=>(target==nil||token==target)&&action.is_none(),
        };
        if matches{dispose_target(env,entry);}else{keep.push(entry);}
    }
    env.objc.borrow_mut::<Command>(this).targets=keep;
    changed(env);
}
fn object_option(env:&mut Environment,this:id,key:&'static str)->id {
    let options=env.objc.borrow::<Command>(this).options;
    let key=ns_string::get_static_str(env,key);msg![env;options objectForKey:key]
}
fn set_option(env:&mut Environment,this:id,key:&'static str,value:id) {
    let mut options=env.objc.borrow::<Command>(this).options;
    if options==nil {options=msg_class![env;NSMutableDictionary new];env.objc.borrow_mut::<Command>(this).options=options;}
    let key=ns_string::get_static_str(env,key);
    if value==nil{()=msg![env;options removeObjectForKey:key];}else{()=msg![env;options setObject:value forKey:key];}
    changed(env);
}
fn set_integer(env:&mut Environment,this:id,key:&'static str,value:i32) {
    let number:id=msg_class![env;NSNumber numberWithInt:value];set_option(env,this,key,number);
}
fn set_bool(env:&mut Environment,this:id,key:&'static str,value:bool) {
    let number:id=msg_class![env;NSNumber numberWithBool:value];set_option(env,this,key,number);
}
fn set_skip_limit(env:&mut Environment,this:id,value:SkipLimit) {
    env.objc.borrow_mut::<Command>(this).skip_limit=value;
    set_integer(env,this,"kMRMediaRemoteCommandInfoNumberOfAvailableSkips",value.available);
    set_integer(env,this,"kMRMediaRemoteCommandInfoSkipFrequency",value.frequency);
    let interval:id=msg_class![env;NSNumber numberWithDouble:(value.interval)];
    set_option(env,this,"kMRMediaRemoteCommandInfoSkipInterval",interval);
}
fn info(env:&mut Environment,this:id)->id {
    let h=env.objc.borrow::<Command>(this);
    let(code,enabled,options)=(h.code,h.enabled,h.options);
    let options:id=msg![env;options copy];
    let cls=env.objc.get_known_class("_OldNewiOSRemoteCommandInfo",&mut env.mem);
    env.objc.alloc_object(cls,Box::new(Info{code,enabled,options}),&mut env.mem)
}
fn supported(env:&mut Environment,this:id)->id {
    let commands=env.objc.borrow::<Center>(this).commands.values().copied().collect::<Vec<_>>();
    let mut values=Vec::new();
    for command in commands {if has_targets(env,command){values.push(info(env,command));}}
    ns_array::from_vec(env,values) // Transfers the owned elements into the array.
}
fn event_number(env:&mut Environment,this:id,key:&'static str)->f64 {
    let options=env.objc.borrow::<Event>(this).options;
    let key=ns_string::get_static_str(env,key);
    let number:id=msg![env;options objectForKey:key];msg![env;number doubleValue]
}
fn invoke(env:&mut Environment,this:id,event:id)->Vec<i32> {
    if !env.objc.borrow::<Command>(this).enabled{return vec![1];}
    // Snapshot retained targets and copied blocks so callbacks can safely remove
    // themselves, replace registrations, or tear down the owning controller.
    let targets=env.objc.borrow::<Command>(this).targets.clone();
    let mut calls=Vec::new();
    for target in targets {
        match target {
            Target::Selector(slot,sel)=>{
                let target=crate::objc::weak::objc_loadWeakRetained(env,slot);
                if target!=nil{calls.push((target,Some(sel),ConstVoidPtr::null()));}
            }
            Target::Block(block,_)=>{let copy=crate::libc::blocks::copy(env,block);calls.push((nil,None,copy));}
        }
    }
    retain(env,this);retain(env,event);
    let mut result=Vec::new();
    for (target,selector,block) in calls {
        if let Some(selector)=selector {
            let status:i32=msg_send(env,(target,selector,event));result.push(status);release(env,target);
        }else{
            let invoke:u32=env.mem.read(block.cast::<u32>()+3);
            let status:i32=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,event));
            result.push(status);crate::libc::blocks::release_block(env,block);
        }
    }
    release(env,event);release(env,this);
    if result.is_empty(){result.push(100);}
    result
}
fn dispatch(env:&mut Environment,this:id,code:u32,options:id)->id {
    let lookup=match code{9=>8,11=>10,_=>code};
    let command=env.objc.borrow::<Center>(this).commands.get(&lookup).copied();
    let statuses=if let Some(command)=command {
        let event:id=msg_class![env;MPRemoteCommandEvent eventWithCommand:command mediaRemoteType:code options:options];
        invoke(env,command,event)
    }else{vec![100]};
    let array:id=msg_class![env;NSMutableArray array];
    for status in statuses{let number:id=msg_class![env;NSNumber numberWithInt:status];()=msg![env;array addObject:number];}
    array
}
fn complete(env:&mut Environment,block:ConstVoidPtr,result:id) {
    if block.is_null(){return;}
    let block=crate::libc::blocks::copy(env,block);
    let invoke:u32=env.mem.read(block.cast::<u32>()+3);
    let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,result));
    crate::libc::blocks::release_block(env,block);
}

// The command identities and concrete classes below are the iOS9 MediaPlayer
// contracts, not the unrelated MPUTransportControl UI enumeration.
pub(crate) const CLASSES:ClassExports=objc_classes! {
(env,this,_cmd);
@implementation MPRemoteCommandCenter:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Center>::default(),&mut env.mem)}
+ (id)sharedCommandCenter {shared(env)}
- (id)playCommand {command(env,this,0,"MPRemoteCommand")}
- (id)pauseCommand {command(env,this,1,"MPRemoteCommand")}
- (id)togglePlayPauseCommand {command(env,this,2,"MPRemoteCommand")}
- (id)stopCommand {command(env,this,3,"MPRemoteCommand")}
- (id)nextTrackCommand {command(env,this,4,"MPSkipTrackCommand")}
- (id)previousTrackCommand {command(env,this,5,"MPSkipTrackCommand")}
- (id)advanceShuffleModeCommand {command(env,this,6,"MPRemoteCommand")}
- (id)advanceRepeatModeCommand {command(env,this,7,"MPRemoteCommand")}
- (id)seekForwardCommand {command(env,this,8,"MPRemoteCommand")}
- (id)seekBackwardCommand {command(env,this,10,"MPRemoteCommand")}
- (id)skipForwardCommand {command(env,this,17,"MPSkipIntervalCommand")}
- (id)skipBackwardCommand {command(env,this,18,"MPSkipIntervalCommand")}
- (id)changePlaybackRateCommand {command(env,this,19,"MPChangePlaybackRateCommand")}
- (id)ratingCommand {command(env,this,20,"MPRatingCommand")}
- (id)likeCommand {command(env,this,21,"MPFeedbackCommand")}
- (id)dislikeCommand {command(env,this,22,"MPFeedbackCommand")}
- (id)bookmarkCommand {command(env,this,23,"MPFeedbackCommand")}
- (id)changePlaybackPositionCommand {command(env,this,24,"MPChangePlaybackPositionCommand")}
- (id)changeRepeatModeCommand {command(env,this,25,"MPChangeRepeatModeCommand")}
- (id)changeShuffleModeCommand {command(env,this,26,"MPChangeShuffleModeCommand")}
- (id)enableLanguageOptionCommand {command(env,this,27,"MPRemoteCommand")}
- (id)disableLanguageOptionCommand {command(env,this,28,"MPRemoteCommand")}
- (id)specialSeekForwardCommand {command(env,this,109,"MPRemoteCommand")}
- (id)specialSeekBackwardCommand {command(env,this,110,"MPRemoteCommand")}
- (id)buyTrackCommand {command(env,this,117,"MPPurchaseCommand")}
- (id)buyAlbumCommand {command(env,this,118,"MPPurchaseCommand")}
- (id)preOrderAlbumCommand {command(env,this,119,"MPPurchaseCommand")}
- (id)cancelDownloadCommand {command(env,this,120,"MPPurchaseCommand")}
- (id)createRadioStationCommand {command(env,this,121,"MPRemoteCommand")}
- (id)setPlaybackQueueCommand {command(env,this,122,"MPSetPlaybackQueueCommand")}
- (id)insertIntoPlaybackQueueCommand {command(env,this,125,"MPRemoteCommand")}
- (id)addNowPlayingItemToLibraryCommand {command(env,this,127,"MPFeedbackCommand")}
- (id)addItemToLibraryCommand {command(env,this,128,"MPFeedbackCommand")}
- (id)_copySupportedCommands {supported(env,this)}
- (id)_activeCommands {
    let values=env.objc.borrow::<Center>(this).commands.values().copied().collect::<Vec<_>>();
    for &value in &values{retain(env,value);}
    let array=ns_array::from_vec(env,values);autorelease(env,array)
}
- (id)_pushMediaRemoteCommand:(u32)code withOptions:(id)options {dispatch(env,this,code,options)}
- (())_pushMediaRemoteCommand:(u32)code withOptions:(id)options completion:(ConstVoidPtr)completion {
    let result=dispatch(env,this,code,options);complete(env,completion,result);
}
- (())remoteCommandDidMutatePropagatableProperty:(id)_command {changed(env);}
- (())dealloc {
    let commands=std::mem::take(&mut env.objc.borrow_mut::<Center>(this).commands);
    for (_,command)in commands{release(env,command);}env.objc.dealloc_object(this,&mut env.mem);
}
@end
@implementation MPRemoteCommand:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Command>::default(),&mut env.mem)}
- (id)initWithMediaRemoteCommandType:(u32)code {env.objc.borrow_mut::<Command>(this).code=code;this}
- (u32)mediaRemoteCommandType {env.objc.borrow::<Command>(this).code}
- (bool)isEnabled {env.objc.borrow::<Command>(this).enabled}
- (())setEnabled:(bool)value {
    let old=std::mem::replace(&mut env.objc.borrow_mut::<Command>(this).enabled,value);
    if old!=value{changed(env);}
}
- (bool)hasTargets {has_targets(env,this)}
- (bool)isSupported {has_targets(env,this)}
- (())addTarget:(id)target action:(SEL)action {add_target(env,this,target,action);}
- (id)addTargetWithHandler:(ConstVoidPtr)block {
    if block.is_null(){return nil;}
    let block=crate::libc::blocks::copy(env,block);
    let token:id=msg_class![env;NSObject new];
    env.objc.borrow_mut::<Command>(this).targets.push(Target::Block(block,token));
    changed(env);token
}
- (())removeTarget:(id)target {remove_target(env,this,target,None);}
- (())removeTarget:(id)target action:(SEL)action {remove_target(env,this,target,Some(action));}
- (id)createCommandInfoRepresentation {info(env,this)}
- (id)_mediaRemoteCommandInfoOptions {env.objc.borrow::<Command>(this).options}
- (())invokeCommandWithEvent:(id)event completion:(ConstVoidPtr)completion {
    let results=invoke(env,this,event);
    let array:id=msg_class![env;NSMutableArray array];
    for status in results{let number:id=msg_class![env;NSNumber numberWithInt:status];()=msg![env;array addObject:number];}
    complete(env,completion,array);
}
- (())dealloc {
    let h=env.objc.borrow_mut::<Command>(this);
    let (targets,options)=(std::mem::take(&mut h.targets),h.options);
    for target in targets{dispose_target(env,target);}release(env,options);
    env.objc.dealloc_object(this,&mut env.mem);
}
@end
@implementation MPSkipTrackCommand:MPRemoteCommand
- (SkipLimit)skipLimit {env.objc.borrow::<Command>(this).skip_limit}
- (())setSkipLimit:(SkipLimit)value {set_skip_limit(env,this,value);}
@end
@implementation MPSkipIntervalCommand:MPRemoteCommand
- (id)preferredIntervals {object_option(env,this,"kMRMediaRemoteCommandInfoPreferredIntervalsKey")}
- (())setPreferredIntervals:(id)value {set_option(env,this,"kMRMediaRemoteCommandInfoPreferredIntervalsKey",value);}
@end
@implementation MPChangePlaybackRateCommand:MPRemoteCommand
- (id)supportedPlaybackRates {object_option(env,this,"kMRMediaRemoteCommandInfoSupportedPlaybackRates")}
- (())setSupportedPlaybackRates:(id)value {set_option(env,this,"kMRMediaRemoteCommandInfoSupportedPlaybackRates",value);}
@end
@implementation MPChangePlaybackPositionCommand:MPRemoteCommand
- (bool)canBeControlledByScrubbing {let value=object_option(env,this,"kMRMediaRemoteCommandInfoCanBeControlledByScrubbingKey");msg![env;value boolValue]}
- (())setCanBeControlledByScrubbing:(bool)value {set_bool(env,this,"kMRMediaRemoteCommandInfoCanBeControlledByScrubbingKey",value);}
@end
@implementation MPChangeRepeatModeCommand:MPRemoteCommand
- (u32)currentRepeatType {let value=object_option(env,this,"kMRMediaRemoteCommandInfoRepeatMode");let mode:u32=msg![env;value unsignedIntValue];match mode{2=>1,3=>2,_=>0}}
- (())setCurrentRepeatType:(u32)value {let mode=match value{1=>2,2=>3,_=>1};set_integer(env,this,"kMRMediaRemoteCommandInfoRepeatMode",mode);}
@end
@implementation MPChangeShuffleModeCommand:MPRemoteCommand
- (u32)currentShuffleType {let value=object_option(env,this,"kMRMediaRemoteCommandInfoShuffleMode");let mode:u32=msg![env;value unsignedIntValue];match mode{2=>2,3=>1,_=>0}}
- (())setCurrentShuffleType:(u32)value {let mode=match value{1=>3,2=>2,_=>1};set_integer(env,this,"kMRMediaRemoteCommandInfoShuffleMode",mode);}
@end
@implementation MPFeedbackCommand:MPRemoteCommand
- (bool)isActive {let value=object_option(env,this,"kMRMediaRemoteCommandInfoIsActiveKey");msg![env;value boolValue]}
- (())setActive:(bool)value {set_bool(env,this,"kMRMediaRemoteCommandInfoIsActiveKey",value);}
- (id)localizedTitle {object_option(env,this,"kMRMediaRemoteCommandInfoLocalizedTitleKey")}
- (())setLocalizedTitle:(id)value {set_option(env,this,"kMRMediaRemoteCommandInfoLocalizedTitleKey",value);}
- (id)localizedShortTitle {object_option(env,this,"kMRMediaRemoteCommandInfoLocalizedShortTitleKey")}
- (())setLocalizedShortTitle:(id)value {set_option(env,this,"kMRMediaRemoteCommandInfoLocalizedShortTitleKey",value);}
@end
@implementation MPRatingCommand:MPRemoteCommand
- (f32)minimumRating {let value=object_option(env,this,"kMRMediaRemoteCommandInfoMinimumRatingKey");msg![env;value floatValue]}
- (())setMinimumRating:(f32)value {let number:id=msg_class![env;NSNumber numberWithFloat:value];set_option(env,this,"kMRMediaRemoteCommandInfoMinimumRatingKey",number);}
- (f32)maximumRating {let value=object_option(env,this,"kMRMediaRemoteCommandInfoMaximumRatingKey");msg![env;value floatValue]}
- (())setMaximumRating:(f32)value {let number:id=msg_class![env;NSNumber numberWithFloat:value];set_option(env,this,"kMRMediaRemoteCommandInfoMaximumRatingKey",number);}
@end
@implementation MPPurchaseCommand:MPRemoteCommand
- (i32)state {let value=object_option(env,this,"kMRMediaRemoteCommandInfoPurchaseCommandState");msg![env;value intValue]}
- (())setState:(i32)value {set_integer(env,this,"kMRMediaRemoteCommandInfoPurchaseCommandState",value);}
@end
@implementation MPSetPlaybackQueueCommand:MPRemoteCommand
- (id)supportedQueueTypes {object_option(env,this,"kMRMediaRemoteCommandInfoSpecializedQueues")}
- (())setSupportedQueueTypes:(id)value {set_option(env,this,"kMRMediaRemoteCommandInfoSpecializedQueues",value);}
@end
@implementation _OldNewiOSRemoteCommandInfo:NSObject
- (())dealloc {let options=env.objc.borrow::<Info>(this).options;release(env,options);env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation MPRemoteCommandEvent:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Event>::default(),&mut env.mem)}
+ (id)eventWithCommand:(id)command mediaRemoteType:(u32)code options:(id)options {
    let class=match code {
        8|9|10|11=>"MPSeekCommandEvent",17|18=>"MPSkipIntervalCommandEvent",
        19=>"MPChangePlaybackRateCommandEvent",20=>"MPRatingCommandEvent",
        21|22|23|127|128=>"MPFeedbackCommandEvent",24=>"MPChangePlaybackPositionCommandEvent",
        25=>"MPChangeRepeatModeCommandEvent",26=>"MPChangeShuffleModeCommandEvent",_=>"MPRemoteCommandEvent",
    };
    let cls=env.objc.get_known_class(class,&mut env.mem);
    let event:id=msg![env;cls alloc];
    let event:id=msg![env;event initWithCommand:command mediaRemoteType:code options:options];
    autorelease(env,event)
}
- (id)initWithCommand:(id)command mediaRemoteType:(u32)code options:(id)options {
    retain(env,command);let options:id=msg![env;options copy];
    let timestamp:f64=msg_class![env;NSDate timeIntervalSinceReferenceDate];
    let old=std::mem::replace(env.objc.borrow_mut::<Event>(this),Event{command,code,options,timestamp});
    release(env,old.command);release(env,old.options);this
}
- (id)command {env.objc.borrow::<Event>(this).command}
- (id)mediaRemoteOptions {env.objc.borrow::<Event>(this).options}
- (f64)timestamp {env.objc.borrow::<Event>(this).timestamp}
- (id)contextID {
    let options=env.objc.borrow::<Event>(this).options;
    let key=ns_string::get_static_str(env,"kMRMediaRemoteOptionContextID");msg![env;options objectForKey:key]
}
- (())dealloc {
    let h=env.objc.borrow::<Event>(this);let(c,o)=(h.command,h.options);
    release(env,c);release(env,o);env.objc.dealloc_object(this,&mut env.mem);
}
@end
@implementation MPSeekCommandEvent:MPRemoteCommandEvent
- (u32)type {if matches!(env.objc.borrow::<Event>(this).code,9|11){1}else{0}}
@end
@implementation MPSkipIntervalCommandEvent:MPRemoteCommandEvent
- (f64)interval {event_number(env,this,"kMRMediaRemoteOptionSkipInterval")}
@end
@implementation MPChangePlaybackPositionCommandEvent:MPRemoteCommandEvent
- (f64)positionTime {event_number(env,this,"kMRMediaRemoteOptionPlaybackPosition")}
@end
@implementation MPChangeRepeatModeCommandEvent:MPRemoteCommandEvent
- (u32)repeatType {let mode=event_number(env,this,"kMRMediaRemoteOptionRepeatMode") as u32;match mode{0=>3,2=>1,3=>2,_=>0}}
@end
@implementation MPChangeShuffleModeCommandEvent:MPRemoteCommandEvent
- (u32)shuffleType {let mode=event_number(env,this,"kMRMediaRemoteOptionShuffleMode") as u32;match mode{0=>1000,2=>2,3=>1,_=>0}}
@end
@implementation MPChangePlaybackRateCommandEvent:MPRemoteCommandEvent
- (f32)playbackRate {event_number(env,this,"kMRMediaRemoteOptionPlaybackRate") as f32}
@end
@implementation MPRatingCommandEvent:MPRemoteCommandEvent
- (f32)rating {event_number(env,this,"kMRMediaRemoteOptionRating") as f32}
@end
@implementation MPFeedbackCommandEvent:MPRemoteCommandEvent
@end
};

fn MRMediaRemoteCommandInfoCreate(env:&mut Environment,_allocator:id)->id {
    let cls=env.objc.get_known_class("_OldNewiOSRemoteCommandInfo",&mut env.mem);
    env.objc.alloc_object(cls,Box::<Info>::default(),&mut env.mem)
}
fn MRMediaRemoteSendCommand(env:&mut Environment,code:u32,options:id)->bool {
    let center=shared(env);
    let statuses=dispatch(env,center,code,options);
    let count:u32=msg![env;statuses count];
    for index in 0..count {
        let status:id=msg![env;statuses objectAtIndex:index];
        let value:i32=msg![env;status intValue];if value==0{return true;}
    }
    false
}
fn MRMediaRemoteCommandInfoGetCommand(env:&mut Environment,info:id)->u32 {if info==nil{0}else{env.objc.borrow::<Info>(info).code}}
fn MRMediaRemoteCommandInfoSetCommand(env:&mut Environment,info:id,code:u32){if info!=nil{env.objc.borrow_mut::<Info>(info).code=code;}}
fn MRMediaRemoteCommandInfoGetEnabled(env:&mut Environment,info:id)->bool {info!=nil&&env.objc.borrow::<Info>(info).enabled}
fn MRMediaRemoteCommandInfoSetEnabled(env:&mut Environment,info:id,enabled:bool){if info!=nil{env.objc.borrow_mut::<Info>(info).enabled=enabled;}}
fn MRMediaRemoteCommandInfoSetOptions(env:&mut Environment,info:id,options:id){
    if info==nil{return;}
    let options:id=msg![env;options copy];
    let old=std::mem::replace(&mut env.objc.borrow_mut::<Info>(info).options,options);release(env,old);
}
fn MRMediaRemoteCommandInfoCopyValueForKey(env:&mut Environment,info:id,key:id)->id {
    if info==nil{return nil;}
    let options=env.objc.borrow::<Info>(info).options;
    let value:id=msg![env;options objectForKey:key];retain(env,value)
}
fn MRMediaRemoteCommandInfoGetBooleanValueForKey(env:&mut Environment,info:id,key:id)->bool {
    let value=MRMediaRemoteCommandInfoCopyValueForKey(env,info,key);
    let result:bool=msg![env;value boolValue];release(env,value);result
}
fn MRMediaRemoteCommandInfoGetIntegerValueForKey(env:&mut Environment,info:id,key:id)->i32 {
    let value=MRMediaRemoteCommandInfoCopyValueForKey(env,info,key);
    let result:i32=msg![env;value intValue];release(env,value);result
}
const FUNCTIONS:FunctionExports=&[
    export_c_func!(MRMediaRemoteSendCommand(_,_)),
    export_c_func!(MRMediaRemoteCommandInfoCreate(_)),
    export_c_func!(MRMediaRemoteCommandInfoGetCommand(_)),
    export_c_func!(MRMediaRemoteCommandInfoSetCommand(_,_)),
    export_c_func!(MRMediaRemoteCommandInfoGetEnabled(_)),
    export_c_func!(MRMediaRemoteCommandInfoSetEnabled(_,_)),
    export_c_func!(MRMediaRemoteCommandInfoSetOptions(_,_)),
    export_c_func!(MRMediaRemoteCommandInfoCopyValueForKey(_,_)),
    export_c_func!(MRMediaRemoteCommandInfoGetBooleanValueForKey(_,_)),
    export_c_func!(MRMediaRemoteCommandInfoGetIntegerValueForKey(_,_)),
];
const CONSTANTS:&[(&str,HostConstant)]=&[
    ("_kMRMediaRemoteCommandInfoCanBeControlledByScrubbingKey",HostConstant::NSString("kMRMediaRemoteCommandInfoCanBeControlledByScrubbingKey")),
    ("_kMRMediaRemoteCommandInfoIsActiveKey",HostConstant::NSString("kMRMediaRemoteCommandInfoIsActiveKey")),
    ("_kMRMediaRemoteCommandInfoLocalizedShortTitleKey",HostConstant::NSString("kMRMediaRemoteCommandInfoLocalizedShortTitleKey")),
    ("_kMRMediaRemoteCommandInfoLocalizedTitleKey",HostConstant::NSString("kMRMediaRemoteCommandInfoLocalizedTitleKey")),
    ("_kMRMediaRemoteCommandInfoMaximumRatingKey",HostConstant::NSString("kMRMediaRemoteCommandInfoMaximumRatingKey")),
    ("_kMRMediaRemoteCommandInfoMinimumRatingKey",HostConstant::NSString("kMRMediaRemoteCommandInfoMinimumRatingKey")),
    ("_kMRMediaRemoteCommandInfoNumberOfAvailableSkips",HostConstant::NSString("kMRMediaRemoteCommandInfoNumberOfAvailableSkips")),
    ("_kMRMediaRemoteCommandInfoPlaybackQueueType",HostConstant::NSString("kMRMediaRemoteCommandInfoPlaybackQueueType")),
    ("_kMRMediaRemoteCommandInfoPreferredIntervalsKey",HostConstant::NSString("kMRMediaRemoteCommandInfoPreferredIntervalsKey")),
    ("_kMRMediaRemoteCommandInfoPresentationStyleKey",HostConstant::NSString("kMRMediaRemoteCommandInfoPresentationStyleKey")),
    ("_kMRMediaRemoteCommandInfoPurchaseCommandState",HostConstant::NSString("kMRMediaRemoteCommandInfoPurchaseCommandState")),
    ("_kMRMediaRemoteCommandInfoRepeatMode",HostConstant::NSString("kMRMediaRemoteCommandInfoRepeatMode")),
    ("_kMRMediaRemoteCommandInfoShuffleMode",HostConstant::NSString("kMRMediaRemoteCommandInfoShuffleMode")),
    ("_kMRMediaRemoteCommandInfoSkipFrequency",HostConstant::NSString("kMRMediaRemoteCommandInfoSkipFrequency")),
    ("_kMRMediaRemoteCommandInfoSkipInterval",HostConstant::NSString("kMRMediaRemoteCommandInfoSkipInterval")),
    ("_kMRMediaRemoteCommandInfoSpecializedQueues",HostConstant::NSString("kMRMediaRemoteCommandInfoSpecializedQueues")),
    ("_kMRMediaRemoteCommandInfoSupportedPlaybackRates",HostConstant::NSString("kMRMediaRemoteCommandInfoSupportedPlaybackRates")),
    ("_kMRMediaRemoteSupportedCommandsDidChangeNotification",HostConstant::NSString("kMRMediaRemoteSupportedCommandsDidChangeNotification")),
];
pub(crate) const DYLIB:HostDylib=HostDylib{
    path:"/System/Library/PrivateFrameworks/MediaRemote.framework/MediaRemote",aliases:&[],
    class_exports:&[],constant_exports:&[CONSTANTS],function_exports:&[FUNCTIONS],
};
