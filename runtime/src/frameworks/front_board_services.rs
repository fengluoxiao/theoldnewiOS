/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! FrontBoard's serial callback queue. Scheduling is generic; no application
//! launch/scene completion, UI layout, windows or controls are fabricated.
use crate::{
    abi::{CallFromHost,GuestFunction},dyld::{HostDylib,HostFunction},
    frameworks::{core_foundation::cf_run_loop::oldnewios_driver,
        foundation::{ns_run_loop::NSDefaultRunLoopMode,ns_string}},
    libc::blocks,mem::{ConstVoidPtr,MutVoidPtr},
    objc::{autorelease,id,msg,msg_class,nil,objc_classes,release,retain,ClassExports,HostObject,NSZonePtr},
    Environment,
};
use std::collections::VecDeque;
pub(crate) mod native_scene;
mod application_service;
mod scene_settings;

fn require_baseboard(env:&Environment){
    assert!(env.bins.iter().any(|image|image.name=="/System/Library/PrivateFrameworks/BaseBoard.framework/BaseBoard"),
        "Original scene settings require the matching original BaseBoard resource image");
}

struct Serial {
    queue:MutVoidPtr,modes:id,items:VecDeque<ConstVoidPtr>,semaphores:Vec<MutVoidPtr>,
}
impl HostObject for Serial {}
struct Deferred {queue:id,block:ConstVoidPtr}
impl HostObject for Deferred {}
fn function(env:&mut Environment,name:&str)->GuestFunction {
    env.dyld.create_proc_address(&mut env.mem,&mut env.cpu,name)
        .unwrap_or_else(|_|panic!("Missing FrontBoard scheduling dependency {}",name))
}
fn dispatch_retain(env:&mut Environment,queue:MutVoidPtr){let f=function(env,"_dispatch_retain");let _:()=f.call_from_host(env,(queue,));}
fn dispatch_release(env:&mut Environment,queue:MutVoidPtr){let f=function(env,"_dispatch_release");let _:()=f.call_from_host(env,(queue,));}
fn main_queue(env:&mut Environment)->MutVoidPtr {let f=function(env,"_dispatch_get_main_queue");f.call_from_host(env,())}

fn mode_set(env:&mut Environment,modes:id)->id {
    let values:id=msg_class![env;NSMutableSet new];
    if modes!=nil {
        let class=env.objc.get_known_class("NSString",&mut env.mem);
        let string:bool=msg![env;modes isKindOfClass:class];
        if string{()=msg![env;values addObject:modes];}else{
            let modes=if env.objc.object_has_method_named(&env.mem,modes,"allObjects"){
                msg![env;modes allObjects]
            }else{modes};
            let count:u32=msg![env;modes count];
            for index in 0..count{let mode:id=msg![env;modes objectAtIndex:index];()=msg![env;values addObject:mode];}
        }
    }
    let count:u32=msg![env;values count];
    if count==0{let mode=ns_string::get_static_str(env,NSDefaultRunLoopMode);()=msg![env;values addObject:mode];}
    values
}
fn initialize(env:&mut Environment,this:id,queue:MutVoidPtr,modes:id)->id {
    // The original initializer defaults an empty mode collection to the
    // default run-loop mode; a supplied dispatch queue takes precedence.
    let (queue,modes)=if queue.is_null(){(main_queue(env),mode_set(env,modes))}else{(queue,nil)};
    dispatch_retain(env,queue);
    let old=env.objc.require_host_object_mut::<Serial>(this);
    let previous_queue=old.queue;let previous_modes=old.modes;
    old.queue=queue;old.modes=modes;
    if !previous_queue.is_null(){dispatch_release(env,previous_queue);}release(env,previous_modes);
    this
}
fn assert_queue(env:&mut Environment,this:id){
    let host=env.objc.require_host_object::<Serial>(this);
    let (queue,modes)=(host.queue,host.modes);
    if modes!=nil{assert_eq!(env.current_thread,0,"FrontBoard main-mode callbacks require the main thread");}
    else{
        let f=function(env,"_dispatch_get_current_queue");let current:MutVoidPtr=f.call_from_host(env,());
        assert!(crate::libc::dispatch::oldnewios_objects::is_on_queue(env,current,queue),"FrontBoard callback ran outside its dispatch queue");
    }
}
fn next(env:&mut Environment,this:id)->bool {
    assert_queue(env,this);
    let block=env.objc.require_host_object_mut::<Serial>(this).items.pop_front();
    let Some(block)=block else{return false;};
    // Remove before invoking, allowing the same reentrant _performNext path
    // used by FrontBoard's nested run-loop spin. No queue borrow spans a call.
    retain(env,this);
    let pool:id=msg_class![env;NSAutoreleasePool new];
    blocks::invoke(env,block.cast_mut().cast());
    blocks::release_block(env,block);release(env,pool);release(env,this);true
}
fn invoke_one(env:&mut Environment,block:ConstVoidPtr){
    let queue=blocks::host::capture(env,block);next(env,queue);
}
fn enqueue(env:&mut Environment,this:id,block:ConstVoidPtr){
    if block.is_null(){return;}
    let owned=blocks::copy(env,block);
    let host=env.objc.require_host_object_mut::<Serial>(this);
    host.items.push_back(owned);
    let (queue,modes,semaphores)=(host.queue,host.modes,host.semaphores.clone());
    let invoke:HostFunction=&(invoke_one as fn(&mut Environment,ConstVoidPtr));
    let wrapper=blocks::host::create(env,this,invoke);
    if modes!=nil{
        let loop_:id=msg_class![env;NSRunLoop mainRunLoop];
        oldnewios_driver::enqueue_block(env,loop_,modes,wrapper.cast_mut().cast());
        oldnewios_driver::wake(env,loop_);
    }else{
        let f=function(env,"_dispatch_async");let _:()=f.call_from_host(env,(queue,wrapper.cast_mut()));
    }
    blocks::release_block(env,wrapper);
    for semaphore in semaphores{
        let f=function(env,"_dispatch_semaphore_signal");let _:i32=f.call_from_host(env,(semaphore,));
    }
}
fn deferred(env:&mut Environment,context:MutVoidPtr){
    let job:id=context.cast();
    let data=env.objc.require_host_object::<Deferred>(job);let (queue,block)=(data.queue,data.block);
    enqueue(env,queue,block);release(env,job);
}
fn after(env:&mut Environment,this:id,delay:f64,block:ConstVoidPtr){
    if block.is_null(){return;}
    assert!(delay.is_finite(),"FrontBoard callback delay must be finite");
    let nanos=(delay.max(0.0)*1_000_000_000.0).min(i64::MAX as f64) as i64;
    let block=blocks::copy(env,block);retain(env,this);
    let class=env.objc.get_known_class("_OldNewiOSDeferredFrontBoardCall",&mut env.mem);
    let job=env.objc.alloc_object(class,Box::new(Deferred{queue:this,block}),&mut env.mem);
    let f=function(env,"_dispatch_time");let when:u64=f.call_from_host(env,(0u64,nanos));
    let callback:HostFunction=&(deferred as fn(&mut Environment,MutVoidPtr));
    let callback=env.dyld.create_guest_function(&mut env.mem,"FrontBoard delayed enqueue",callback);
    let queue=env.objc.require_host_object::<Serial>(this).queue;
    let context:MutVoidPtr=job.cast();
    let f=function(env,"_dispatch_after_f");let _:()=f.call_from_host(env,(when,queue,context,callback));
}

pub const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation FBSSerialQueue: NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {
    env.objc.alloc_object(this,Box::new(Serial{queue:MutVoidPtr::null(),modes:nil,items:VecDeque::new(),semaphores:Vec::new()}),&mut env.mem)
}
+ (id)queueWithMainRunLoopModes:(id)modes {
    let object:id=msg![env;this alloc];initialize(env,object,MutVoidPtr::null(),modes);autorelease(env,object)
}
+ (id)queueWithDispatchQueue:(id)queue {
    let object:id=msg![env;this alloc];initialize(env,object,queue.cast(),nil);autorelease(env,object)
}
- (id)init {initialize(env,this,MutVoidPtr::null(),nil)}
- (id)_initWithDispatchQueue:(id)queue mainRunLoopModes:(id)modes {initialize(env,this,queue.cast(),modes)}
- (())performAsync:(id)block {enqueue(env,this,block.cast_const().cast());}
- (())_queue_performAsync:(id)block {enqueue(env,this,block.cast_const().cast());}
- (())performAfter:(f64)delay withBlock:(id)block {after(env,this,delay,block.cast_const().cast());}
- (())assertOnQueue {assert_queue(env,this);}
- (bool)isEqual:(id)other {
    if this==other{return true;}
    let Some(other)=env.objc.get_host_object(other).and_then(|value|value.as_any().downcast_ref::<Serial>())else{return false;};
    let (other_queue,other_modes)=(other.queue,other.modes);
    let host=env.objc.require_host_object::<Serial>(this);
    if host.queue!=other_queue{return false;}
    let modes=host.modes;
    modes==other_modes||(modes!=nil&&other_modes!=nil&&msg![env;modes isEqual:other_modes])
}
- (u32)hash {
    let host=env.objc.require_host_object::<Serial>(this);
    let (queue,modes)=(host.queue,host.modes);
    let hash:u32=if modes==nil{0}else{msg![env;modes hash]};
    queue.to_bits().rotate_left(5)^hash
}
- (id)description {
    let host=env.objc.require_host_object::<Serial>(this);
    let text=format!("<FBSSerialQueue {:?}; dispatch={:?}; runLoopModes={:?}>",this,host.queue,host.modes);
    let text=ns_string::from_rust_string(env,text);autorelease(env,text)
}
- (bool)_hasNext {assert_queue(env,this);!env.objc.require_host_object::<Serial>(this).items.is_empty()}
- (bool)_performNext {next(env,this)}
- (())_performNextFromRunLoopSource {while next(env,this){}}
- (())_registerEnqueueSemaphore:(id)semaphore {
    let semaphore=semaphore.cast();
    if !env.objc.require_host_object::<Serial>(this).semaphores.contains(&semaphore){
        dispatch_retain(env,semaphore);env.objc.require_host_object_mut::<Serial>(this).semaphores.push(semaphore);
    }
}
- (())_deregisterEnqueueSemaphore:(id)semaphore {
    let semaphore=semaphore.cast();
    let list=&mut env.objc.require_host_object_mut::<Serial>(this).semaphores;
    if let Some(index)=list.iter().position(|&item|item==semaphore){list.remove(index);dispatch_release(env,semaphore);}
}
- (())dealloc {
    let host=env.objc.require_host_object_mut::<Serial>(this);
    let (queue,modes,blocks,semaphores)=(host.queue,host.modes,std::mem::take(&mut host.items),std::mem::take(&mut host.semaphores));
    for block in blocks{blocks::release_block(env,block);}for semaphore in semaphores{dispatch_release(env,semaphore);}
    if !queue.is_null(){dispatch_release(env,queue);}release(env,modes);env.objc.dealloc_object(this,&mut env.mem);
}
@end
@implementation _OldNewiOSDeferredFrontBoardCall: NSObject
- (())dealloc {
    let data=env.objc.require_host_object::<Deferred>(this);let (queue,block)=(data.queue,data.block);
    release(env,queue);blocks::release_block(env,block);env.objc.dealloc_object(this,&mut env.mem);
}
@end
};
pub const DYLIB:HostDylib=HostDylib{
    path:"/System/Library/PrivateFrameworks/FrontBoardServices.framework/FrontBoardServices",aliases:&[],
    class_exports:&[CLASSES,application_service::CLASSES,scene_settings::CLASSES],constant_exports:&[],function_exports:&[],
};
