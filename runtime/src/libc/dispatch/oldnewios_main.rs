/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Main-queue callbacks execute on guest thread zero through the run loop.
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
}
impl HostObject for MainJob {}

pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation _OldNewiOSMainDispatchJob: NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {
    env.objc.alloc_object(this,Box::<MainJob>::default(),&mut env.mem)
}
- (id)execute:(id)_argument {
    assert_eq!(env.current_thread,0,"Main dispatch callbacks require the guest main thread");
    let work=env.objc.borrow_mut::<MainJob>(this).work.take();
    if let Some(work)=work {
        super::with_queue(env,MutVoidPtr::from_bits(super::MAIN_QUEUE_PTR),|env| work.invoke(env));
    }
    nil
}
- (())dealloc {
    let work=env.objc.borrow_mut::<MainJob>(this).work.take();
    if let Some(work)=work {work.dispose(env);}
    env.objc.dealloc_object(this,&mut env.mem)
}
@end
};

fn submit(env: &mut Environment, work: Work, synchronous: bool) {
    let job: id = msg_class![env; _OldNewiOSMainDispatchJob new];
    env.objc.borrow_mut::<MainJob>(job).work = Some(work);
    let selector = env
        .objc
        .register_host_selector("execute:".into(), &mut env.mem);
    let operation: id = msg_class![env; NSInvocationOperation alloc];
    let operation: id = msg![env; operation initWithTarget:job selector:selector object:nil];
    release(env, job);
    crate::frameworks::foundation::ns_operation::enqueue_dispatch_main(env, operation);
    if synchronous {
        let _: () = msg![env; operation waitUntilFinished];
    }
    release(env, operation);
}
pub(super) fn block(env: &mut Environment, block: MutVoidPtr, synchronous: bool) {
    if !block.is_null() {
        // The caller's stack and captured objects may disappear before a
        // deferred callback. NSInvocationOperation owns this job until done
        // or cancelled; either path releases its independently copied block.
        let owned = blocks::copy(env, block.cast_const());
        submit(env, Work::Block(owned), synchronous);
    }
}
pub(super) fn function(
    env: &mut Environment,
    context: MutVoidPtr,
    function: GuestFunction,
    synchronous: bool,
) {
    if function != GuestFunction::null_ptr() {
        submit(env, Work::Function(function, context), synchronous);
    }
}
