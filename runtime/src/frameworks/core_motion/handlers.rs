/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Core Motion push delivery on the requested guest operation queue.
use super::*;
use crate::{
    abi::{CallFromHost, GuestFunction},
    libc::blocks,
    mem::ConstVoidPtr,
    objc::{msg, release, retain},
};
use std::{
    cell::RefCell,
    rc::{Rc, Weak},
    time::{Duration, Instant},
};

pub(super) type Slots = [Option<Rc<RefCell<Subscription>>>; 3];
pub(super) struct Subscription {
    manager: id,
    kind: u32,
    queue: id,
    handler: ConstVoidPtr,
    active: bool,
    pending: Option<u64>,
    sequence: u64,
    last: Option<f64>,
    next: Instant,
}
#[derive(Default)]
pub struct State {
    subscriptions: Vec<Weak<RefCell<Subscription>>>,
    pumping: bool,
}
#[derive(Default)]
struct Delivery {
    subscription: Weak<RefCell<Subscription>>,
    token: u64,
    handler: ConstVoidPtr,
    data: id,
}
impl HostObject for Delivery {}
struct Pending(Rc<RefCell<Subscription>>, u64);
impl Drop for Pending {
    fn drop(&mut self) {
        let mut state = self.0.borrow_mut();
        if state.pending == Some(self.1) {
            state.pending = None;
        }
    }
}
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation OldNewiOSMotionDelivery:NSObject
- (id)deliver:(id)_unused {
    let h=env.objc.borrow::<Delivery>(this);
    let (subscription,token,handler,data)=(h.subscription.clone(),h.token,h.handler,h.data);
    if let Some(subscription)=subscription.upgrade() {
        let pending=Pending(subscription.clone(),token);
        let active={let h=subscription.borrow();h.active && h.pending==Some(token)};
        if active {
            // ARM32 Blocks take the Block itself, then data and NSError.
            let address:u32=env.mem.read(handler.cast::<u32>()+3);
            let _:()=GuestFunction::from_addr_with_thumb_bit(address)
                .call_from_host(env,(handler,data,nil));
        }
        drop(pending);
    }
    nil
}
- (())dealloc {
    let h=env.objc.borrow::<Delivery>(this);
    let (subscription,token,handler,data)=(h.subscription.clone(),h.token,h.handler,h.data);
    // A queue may cancel an operation before -main, so clear that ticket too.
    if let Some(subscription)=subscription.upgrade() {drop(Pending(subscription,token));}
    blocks::release_block(env,handler);release(env,data);
    env.objc.dealloc_object(this,&mut env.mem);
}
@end
};
fn set_active(env: &mut Environment, manager: id, kind: u32, active: bool) {
    let h = env.objc.borrow_mut::<CMMotionManagerHostObject>(manager);
    match kind {
        0 => h.accelerometer_active = active,
        1 => h.gyro_active = active,
        _ => h.device_motion_active = active,
    }
}
fn interval(env: &Environment, manager: id, kind: u32) -> Duration {
    let h = env.objc.borrow::<CMMotionManagerHostObject>(manager);
    let rate = match kind {
        0 => h.accelerometer_update_interval,
        1 => h.gyro_update_interval,
        _ => h.device_motion_update_interval,
    };
    Duration::from_secs_f64(if rate.is_finite() && rate > 0.0 {
        rate.clamp(0.005, 60.0)
    } else {
        0.01
    })
}
pub(super) fn stop(env: &mut Environment, manager: id, kind: u32) {
    let old = env
        .objc
        .borrow_mut::<CMMotionManagerHostObject>(manager)
        .callbacks[kind as usize]
        .take();
    if let Some(old) = old {
        let (queue, handler) = {
            let mut h = old.borrow_mut();
            h.active = false;
            h.pending = None;
            (
                std::mem::replace(&mut h.queue, nil),
                std::mem::replace(&mut h.handler, ConstVoidPtr::null()),
            )
        };
        crate::frameworks::foundation::ns_operation::release_stream(env, queue);
        blocks::release_block(env, handler);
        release(env, queue);
    }
}
pub(super) fn stop_all(env: &mut Environment, manager: id) {
    for kind in 0..3 {
        stop(env, manager, kind);
    }
}
pub(super) fn interval_changed(env: &mut Environment, manager: id, kind: u32) {
    if let Some(h) = &env
        .objc
        .borrow::<CMMotionManagerHostObject>(manager)
        .callbacks[kind as usize]
    {
        h.borrow_mut().next = Instant::now();
    }
}
pub(super) fn start(env: &mut Environment, manager: id, kind: u32, queue: id, handler: id) {
    if queue == nil || handler == nil {
        return;
    }
    stop(env, manager, kind);
    let handler = blocks::copy(env, handler.cast_const().cast());
    let queue = retain(env, queue);
    crate::frameworks::foundation::ns_operation::retain_stream(env, queue);
    let subscription = Rc::new(RefCell::new(Subscription {
        manager,
        kind,
        queue,
        handler,
        active: true,
        pending: None,
        sequence: 0,
        last: None,
        next: Instant::now(),
    }));
    env.framework_state
        .core_motion
        .subscriptions
        .push(Rc::downgrade(&subscription));
    env.objc
        .borrow_mut::<CMMotionManagerHostObject>(manager)
        .callbacks[kind as usize] = Some(subscription);
    set_active(env, manager, kind, true);
    bridge::sync(env, manager);
    log!(
        "Core Motion push subscription manager={:?} kind={} queue={:?}",
        manager,
        kind,
        queue
    );
}
pub(crate) fn pump(env: &mut Environment) -> Option<Instant> {
    if env.framework_state.core_motion.subscriptions.is_empty() {
        return None;
    }
    pump_sample(env, native::snapshot())
}
pub(crate) fn pump_sample(env: &mut Environment, sample: native::Sample) -> Option<Instant> {
    if env.framework_state.core_motion.pumping {
        return None;
    }
    env.framework_state.core_motion.pumping = true;
    let subscriptions: Vec<_> = env
        .framework_state
        .core_motion
        .subscriptions
        .iter()
        .filter_map(Weak::upgrade)
        .collect();
    env.framework_state
        .core_motion
        .subscriptions
        .retain(|weak| weak.strong_count() != 0);
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let mut next: Option<Instant> = None;
    for subscription in subscriptions {
        let now = Instant::now();
        let (manager, kind, queue, handler, due) = {
            let h = subscription.borrow();
            if !h.active || h.pending.is_some() {
                continue;
            }
            (h.manager, h.kind, h.queue, h.handler, h.next)
        };
        if due > now {
            next = Some(next.map_or(due, |other| other.min(due)));
            continue;
        }
        let due = now + interval(env, manager, kind);
        next = Some(next.map_or(due, |other| other.min(due)));
        subscription.borrow_mut().next = due;
        let timestamp = sample.values[[0, 4, 8][kind as usize]];
        if sample.flags & (1 << (8 + kind)) == 0
            || !timestamp.is_finite()
            || subscription
                .borrow()
                .last
                .is_some_and(|last| timestamp <= last)
        {
            continue;
        }
        let data = bridge::data_from_sample(env, kind, sample);
        if data == nil {
            continue;
        }
        let token = {
            let mut h = subscription.borrow_mut();
            h.sequence = h.sequence.wrapping_add(1);
            let token = h.sequence;
            h.pending = Some(token);
            h.last = Some(timestamp);
            token
        };
        let handler = blocks::copy(env, handler);
        retain(env, data);
        let class = env
            .objc
            .get_known_class("OldNewiOSMotionDelivery", &mut env.mem);
        let target = env.objc.alloc_object(
            class,
            Box::new(Delivery {
                subscription: Rc::downgrade(&subscription),
                token,
                handler,
                data,
            }),
            &mut env.mem,
        );
        let selector = env.objc.lookup_selector("deliver:").unwrap();
        let operation: id = msg_class![env;NSInvocationOperation alloc];
        let operation: id = msg![env;operation initWithTarget:target selector:selector object:nil];
        () = msg![env;queue addOperation:operation];
        release(env, operation);
        release(env, target);
    }
    release(env, pool);
    env.framework_state.core_motion.pumping = false;
    next
}
