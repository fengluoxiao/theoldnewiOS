/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Queue callbacks own copied work and execute on their actual guest workers.
use crate::{
    abi::{CallFromHost, GuestFunction},
    libc::blocks,
    mem::{ConstVoidPtr, MutVoidPtr},
    objc::{id, msg, msg_class, nil, objc_classes, release, ClassExports, HostObject, NSZonePtr},
    Environment,
};

enum Work {
    Block(ConstVoidPtr),
    Function(GuestFunction, MutVoidPtr),
}
impl Work {
    fn invoke(self, env: &mut Environment) {
        match self {
            Self::Block(block) => {
                blocks::invoke(env, block.cast_mut().cast());
                blocks::release_block(env, block);
            }
            Self::Function(function, context) => {
                let _: () = function.call_from_host(env, (context,));
            }
        }
    }
    fn dispose(self, env: &mut Environment) {
        if let Self::Block(block) = self {
            blocks::release_block(env, block);
        }
    }
}
#[derive(Default)]
struct MainJob {
    work: Option<Work>,
    queue: MutVoidPtr,
    queue_face: MutVoidPtr,
}
impl HostObject for MainJob {}

pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation _OldNewiOSMainDispatchJob: NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {
    env.objc.alloc_object(this,Box::<MainJob>::default(),&mut env.mem)
}
- (id)execute:(id)_argument {
    let queue=env.objc.require_host_object::<MainJob>(this).queue;
    if super::oldnewios_objects::domain(env,queue).main {
        assert_eq!(env.current_thread,0,"Main dispatch callbacks require the guest main thread");
    } else {
        assert_ne!(env.current_thread,0,"Background dispatch requires a guest worker");
    }
    let work=env.objc.require_host_object_mut::<MainJob>(this).work.take();
    if let Some(work)=work {
        super::with_queue(env,queue,|env| work.invoke(env));
    }
    nil
}
- (())dealloc {
    let work=env.objc.require_host_object_mut::<MainJob>(this).work.take();
    let queue=env.objc.require_host_object::<MainJob>(this).queue_face;
    if let Some(work)=work {work.dispose(env);}
    super::oldnewios_objects::release_dispatch(env,queue);
    env.objc.dealloc_object(this,&mut env.mem)
}
@end
};

fn submit(env: &mut Environment, queue: MutVoidPtr, work: Work, synchronous: bool) {
    let queue=super::oldnewios_objects::queue_key(env,queue);
    let domain=super::oldnewios_objects::domain(env,queue);
    if synchronous&&!domain.concurrent {
        let current=super::dispatch_get_current_queue(env);
        let current=super::oldnewios_objects::domain(env,current);
        assert!(!(domain.main&&env.current_thread==0)
            &&(current.concurrent||domain.key!=current.key),
            "dispatch_sync to the currently executing serial domain would deadlock");
    }
    let queue_face=super::oldnewios_objects::retained_queue(env,queue);
    let job: id = msg_class![env; _OldNewiOSMainDispatchJob new];
    let host=env.objc.require_host_object_mut::<MainJob>(job);
    host.work=Some(work);
    host.queue=queue;
    host.queue_face=queue_face;
    let selector = env
        .objc
        .register_host_selector("execute:".into(), &mut env.mem);
    let operation: id = msg_class![env; NSInvocationOperation alloc];
    let operation: id = msg![env; operation initWithTarget:job selector:selector object:nil];
    release(env, job);
    if domain.main {
        crate::frameworks::foundation::ns_operation::enqueue_dispatch_main(env, operation);
    } else {
        let handle=domain.key;
        let concurrent=domain.concurrent;
        let existing=super::get_state(env).worker_queues.get(&handle).copied();
        let destination=if concurrent {
            // Each concurrent item needs an independent guest coroutine: a
            // synchronous operation on one worker can sleep or wait for another
            // item on this same logical concurrent queue.
            msg_class![env;NSOperationQueue new]
        } else if let Some(queue)=existing { queue } else {
            let destination:id=msg_class![env;NSOperationQueue new];
            ()=msg![env;destination setMaxConcurrentOperationCount:1i32];
            // This +new reference belongs to the dispatch state for its full
            // runtime lifetime, preserving FIFO across idle-worker restarts.
            super::get_state(env).worker_queues.insert(handle,destination);
            destination
        };
        ()=msg![env;destination addOperation:operation];
        if concurrent { release(env,destination); }
    }
    if synchronous {
        let _: () = msg![env; operation waitUntilFinished];
    }
    release(env, operation);
}
pub(super) fn block(env: &mut Environment, block: MutVoidPtr, synchronous: bool) {
    block_on(env, MutVoidPtr::from_bits(super::MAIN_QUEUE_PTR), block, synchronous);
}
pub(super) fn block_on(env: &mut Environment, queue: MutVoidPtr, block: MutVoidPtr, synchronous: bool) {
    if !block.is_null() {
        // The caller's stack and captured objects may disappear before a
        // deferred callback. NSInvocationOperation owns this job until done
        // or cancelled; either path releases its independently copied block.
        let owned = blocks::copy(env, block.cast_const());
        submit(env, queue, Work::Block(owned), synchronous);
    }
}
pub(super) fn function(
    env: &mut Environment,
    context: MutVoidPtr,
    function: GuestFunction,
    synchronous: bool,
) {
    function_on(env, MutVoidPtr::from_bits(super::MAIN_QUEUE_PTR), context, function, synchronous);
}
pub(super) fn function_on(env: &mut Environment, queue: MutVoidPtr, context: MutVoidPtr, function: GuestFunction, synchronous: bool) {
    if function != GuestFunction::null_ptr() {
        submit(env, queue, Work::Function(function, context), synchronous);
    }
}
