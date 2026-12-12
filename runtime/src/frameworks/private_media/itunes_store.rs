/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! iTunesStore operations use the ordinary NSOperation lifecycle. Private
//! service failures stay failures and still finish operations/callbacks.
use crate::mem::MutPtr;
use crate::objc::{
    id, msg, msg_class, msg_super, nil, objc_classes, release, retain, ClassExports, HostObject,
    NSZonePtr,
};
use crate::{frameworks::foundation::ns_string, Environment};
use std::collections::HashMap;

#[derive(Default)]
pub(super) struct State {
    queue: id,
    pub(super) bag_cache: id,
    pub(super) network_observer: id,
    pub(super) network_poll: Option<std::time::Instant>,
    operations: HashMap<id, Extra>,
}
#[derive(Default)]
struct Extra {
    error: id,
    bag_dictionary: id,
    context: id,
    delegate: id,
    parent: id,
    success: bool,
    message_main: bool,
    background: bool,
}
#[derive(Default)]
struct Queue {
    queue: id,
    adjusts: bool,
}
impl HostObject for Queue {}
#[derive(Default)]
struct Notice {
    operation: id,
    delegate: id,
    error: id,
    will_start: bool,
    success: bool,
}
impl HostObject for Notice {}
fn set_error(env: &mut Environment, this: id, failure: id) {
    retain(env, failure);
    let state = env
        .framework_state
        .private_media
        .itunes_store
        .operations
        .entry(this)
        .or_default();
    let old = std::mem::replace(&mut state.error, failure);
    release(env, old);
}
fn unavailable(env: &mut Environment, this: id) {
    let cancelled: bool = msg![env;this isCancelled];
    let failure = super::store_services::error(env, cancelled);
    set_error(env, this, failure);
    env.framework_state
        .private_media
        .itunes_store
        .operations
        .entry(this)
        .or_default()
        .success = false;
}
fn send_notice(
    env: &mut Environment,
    this: id,
    delegate: id,
    failure: id,
    will_start: bool,
    success: bool,
) {
    if delegate == nil {
        return;
    }
    let name = if will_start {
        "operationWillStart:"
    } else if success {
        "operationFinished:"
    } else {
        "operation:failedWithError:"
    };
    let selector = env.objc.register_host_selector(name.into(), &mut env.mem);
    let responds: bool = msg![env;delegate respondsToSelector:selector];
    if !responds {
        return;
    }
    retain(env, delegate);
    retain(env, this);
    retain(env, failure);
    if will_start {
        () = msg![env;delegate operationWillStart:this];
    } else if success {
        () = msg![env;delegate operationFinished:this];
    } else {
        () = msg![env;delegate operation:this failedWithError:failure];
    }
    release(env, failure);
    release(env, this);
    release(env, delegate);
}
fn notify(env: &mut Environment, this: id, will_start: bool) {
    let extra = env
        .framework_state
        .private_media
        .itunes_store
        .operations
        .entry(this)
        .or_default();
    let (delegate, success, failure, on_main) = (
        extra.delegate,
        extra.success,
        extra.error,
        extra.message_main,
    );
    if delegate == nil {
        return;
    }
    if on_main && env.current_thread != 0 {
        retain(env, this);
        retain(env, delegate);
        retain(env, failure);
        let job: id = msg_class![env;_OldNewiOSStoreOperationNotice new];
        *env.objc.borrow_mut::<Notice>(job) = Notice {
            operation: this,
            delegate,
            error: failure,
            will_start,
            success,
        };
        let selector = env
            .objc
            .register_host_selector("deliver:".into(), &mut env.mem);
        let operation: id = msg_class![env;NSInvocationOperation alloc];
        let operation: id = msg![env;operation initWithTarget:job selector:selector object:nil];
        release(env, job);
        crate::frameworks::foundation::ns_operation::enqueue_dispatch_main(env, operation);
        release(env, operation);
    } else {
        send_notice(env, this, delegate, failure, will_start, success);
    }
}
fn destination(env: &mut Environment, this: id) -> id {
    env.objc.borrow::<Queue>(this).queue
}
fn adjust(env: &mut Environment, this: id) {
    if env.objc.borrow::<Queue>(this).adjusts {
        let cores = std::thread::available_parallelism()
            .map(|n| n.get())
            .unwrap_or(1)
            .min(i32::MAX as usize) as i32;
        let queue = destination(env, this);
        () = msg![env;queue setMaxConcurrentOperationCount:cores];
    }
}
fn main_queue(env: &mut Environment) -> id {
    let current = env.framework_state.private_media.itunes_store.queue;
    if current != nil {
        return current;
    }
    let queue: id = msg_class![env;ISOperationQueue new];
    env.framework_state.private_media.itunes_store.queue = queue;
    queue
}
pub(super) const CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation ISOperation:NSOperation
    - (id)init{let result:id=msg_super![env;this init];if result!=nil{env.framework_state.private_media.itunes_store.operations.entry(result).or_default();}result}
    - (())main{notify(env,this,true);()=msg![env;this run];notify(env,this,false);}
    - (())run{unavailable(env,this);}
    - (())cancel{let failure=super::store_services::error(env,true);set_error(env,this,failure);env.framework_state.private_media.itunes_store.operations.entry(this).or_default().success=false;()=msg_super![env;this cancel];}
    - (id)error{env.framework_state.private_media.itunes_store.operations.get(&this).map_or(nil,|state|state.error)}
    - (())setError:(id)failure{set_error(env,this,failure);}
    - (bool)success{env.framework_state.private_media.itunes_store.operations.get(&this).is_some_and(|state|state.success)}
    - (())setSuccess:(bool)success{env.framework_state.private_media.itunes_store.operations.entry(this).or_default().success=success;}
    - (id)delegate{env.framework_state.private_media.itunes_store.operations.get(&this).map_or(nil,|state|state.delegate)}
    - (id)threadSafeDelegate{let delegate:id=msg![env;this delegate];retain(env,delegate);crate::objc::autorelease(env,delegate)}
    - (())setDelegate:(id)delegate{env.framework_state.private_media.itunes_store.operations.entry(this).or_default().delegate=delegate;}
    - (bool)shouldMessageMainThread{env.framework_state.private_media.itunes_store.operations.get(&this).is_some_and(|state|state.message_main)}
    - (())setShouldMessageMainThread:(bool)value{env.framework_state.private_media.itunes_store.operations.entry(this).or_default().message_main=value;}
    - (bool)shouldRunWithBackgroundPriority{env.framework_state.private_media.itunes_store.operations.get(&this).is_some_and(|state|state.background)}
    - (())setShouldRunWithBackgroundPriority:(bool)value{env.framework_state.private_media.itunes_store.operations.entry(this).or_default().background=value;}
    - (id)parentOperation{env.framework_state.private_media.itunes_store.operations.get(&this).map_or(nil,|state|state.parent)}
    - (())setParentOperation:(id)parent{env.framework_state.private_media.itunes_store.operations.entry(this).or_default().parent=parent;}
    - (id)uniqueKey{nil}
    - (id)loadedURLBagWithContext:(id)context returningError:(MutPtr<id>)out_error{let(bag,error)=super::url_bag::loaded(env,context);if !out_error.is_null(){env.mem.write(out_error,error);}bag}
    - (bool)loadURLBagWithContext:(id)context returningError:(MutPtr<id>)out_error{let bag:id=msg![env;this loadedURLBagWithContext:context returningError:out_error];bag!=nil}
    - (())dealloc{if let Some(extra)=env.framework_state.private_media.itunes_store.operations.remove(&this){release(env,extra.error);release(env,extra.context);release(env,extra.bag_dictionary);}()=msg_super![env;this dealloc];}
    @end
    @implementation ISLoadURLBagOperation:ISOperation
    - (id)initWithBagContext:(id)context{let result:id=msg_super![env;this init];if result!=nil{let copied:id=msg![env;context copy];let old=std::mem::replace(&mut env.framework_state.private_media.itunes_store.operations.entry(result).or_default().context,copied);release(env,old);}result}
    - (id)context{env.framework_state.private_media.itunes_store.operations.get(&this).map_or(nil,|state|state.context)}
    - (())run{
        let cancelled:bool=msg![env;this isCancelled];if cancelled{unavailable(env,this);return;}
        let context:id=msg![env;this context];
        let(dictionary,error)=super::url_bag::loaded(env,context);
        let cancelled:bool=msg![env;this isCancelled];if cancelled{unavailable(env,this);return;}
        retain(env,dictionary);set_error(env,this,error);
        let extra=env.framework_state.private_media.itunes_store.operations.entry(this).or_default();
        let old=std::mem::replace(&mut extra.bag_dictionary,dictionary);extra.success=dictionary!=nil && error==nil;
        release(env,old);
    }
    - (id)URLBag{env.framework_state.private_media.itunes_store.operations.get(&this).map_or(nil,|state|state.bag_dictionary)}
    @end
    @implementation ISOperationQueue:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Queue>::default(),&mut env.mem)}
    + (id)mainQueue{main_queue(env)}
    - (id)init{let queue:id=msg_class![env;NSOperationQueue new];let old=std::mem::replace(&mut env.objc.borrow_mut::<Queue>(this).queue,queue);release(env,old);this}
    - (())addOperation:(id)operation{adjust(env,this);let queue=destination(env,this);()=msg![env;queue addOperation:operation];}
    - (())addOperations:(id)operations waitUntilFinished:(bool)wait{adjust(env,this);let queue=destination(env,this);()=msg![env;queue addOperations:operations waitUntilFinished:wait];}
    - (id)operations{let queue=destination(env,this);msg![env;queue operations]}
    - (i32)operationCount{let queue=destination(env,this);let count:usize=msg![env;queue operationCount];count.min(i32::MAX as usize)as i32}
    - (i32)maxConcurrentOperationCount{let queue=destination(env,this);msg![env;queue maxConcurrentOperationCount]}
    - (())setMaxConcurrentOperationCount:(i32)value{let queue=destination(env,this);()=msg![env;queue setMaxConcurrentOperationCount:value];}
    - (bool)adjustsMaxConcurrentOperationCount{env.objc.borrow::<Queue>(this).adjusts}
    - (())setAdjustsMaxConcurrentOperationCount:(bool)value{env.objc.borrow_mut::<Queue>(this).adjusts=value;adjust(env,this);}
    - (id)name{let queue=destination(env,this);msg![env;queue name]}
    - (())setName:(id)name{let queue=destination(env,this);()=msg![env;queue setName:name];}
    - (())setSuspended:(bool)suspended{let queue=destination(env,this);()=msg![env;queue setSuspended:suspended];}
    - (bool)isSuspended{let queue=destination(env,this);msg![env;queue isSuspended]}
    - (())cancelAllOperations{let queue=destination(env,this);()=msg![env;queue cancelAllOperations];}
    - (())waitUntilAllOperationsAreFinished{let queue=destination(env,this);()=msg![env;queue waitUntilAllOperationsAreFinished];}
    - (())dealloc{let queue=destination(env,this);release(env,queue);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation _OldNewiOSStoreOperationNotice:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Notice>::default(),&mut env.mem)}
    - (())deliver:(id)_argument{assert_eq!(env.current_thread,0);let h=env.objc.borrow::<Notice>(this);let(a,b,c,d,e)=(h.operation,h.delegate,h.error,h.will_start,h.success);send_notice(env,a,b,c,d,e);}
    - (())dealloc{let h=env.objc.borrow::<Notice>(this);let(a,b,c)=(h.operation,h.delegate,h.error);release(env,a);release(env,b);release(env,c);env.objc.dealloc_object(this,&mut env.mem);}
    @end
};
