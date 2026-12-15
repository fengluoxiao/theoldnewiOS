/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! CF timers share the existing NSTimer scheduler, rather than allocating an
//! NSObject which the scheduler cannot fire. Context ownership follows CF.
use crate::{
    abi::{CallFromHost, GuestFunction},
    dyld::{export_c_func, FunctionExports},
    frameworks::core_foundation::{cf_allocator::{kCFAllocatorDefault, CFAllocatorRef},
        cf_run_loop::CFRunLoopTimerRef, CFIndex},
    libc::blocks,
    mem::{MutPtr, MutVoidPtr, SafeRead},
    objc::{id, msg, msg_class, nil, objc_classes, release, retain, ClassExports, HostObject},
    Environment,
};

#[derive(Clone, Copy, Default)]
#[repr(C)]
pub struct CFRunLoopTimerContext {
    pub version: CFIndex,
    pub info: MutVoidPtr,
    pub retain: GuestFunction,
    pub release: GuestFunction,
    pub copy_description: GuestFunction,
}
unsafe impl SafeRead for CFRunLoopTimerContext {}
const _: [(); 20] = [(); std::mem::size_of::<CFRunLoopTimerContext>()];

struct Target {
    callout: GuestFunction,
    context: CFRunLoopTimerContext,
    interval: f64,
    order: CFIndex,
    tolerance: f64,
    block: id,
    valid: bool,
}
impl HostObject for Target {}

fn target(env: &Environment, timer: id) -> Option<id> {
    let object = crate::frameworks::foundation::ns_timer::transport_target(env, timer)?;
    env.objc.get_host_object(object)?.as_any().downcast_ref::<Target>()?;
    Some(object)
}

pub(super) fn create(env: &mut Environment, allocator: CFAllocatorRef, fire_date: f64,
    interval: f64, _flags: u32, order: CFIndex, callout: GuestFunction,
    context: MutPtr<CFRunLoopTimerContext>) -> id {
    assert!(allocator == kCFAllocatorDefault || env.mem.read(allocator).is_system_default());
    let mut context = if context.is_null() { CFRunLoopTimerContext::default() } else { env.mem.read(context) };
    assert_eq!(context.version, 0, "Unsupported CFRunLoopTimer context version");
    if context.retain != GuestFunction::null_ptr() {
        context.info = context.retain.call_from_host(env, (context.info,));
    }
    let interval = if interval.is_nan() || interval < 0.0 { 0.0 } else { interval };
    let class = env.objc.get_known_class("_touchHLE_CFTimerTarget", &mut env.mem);
    let object = env.objc.alloc_object(class, Box::new(Target {
        callout, context, interval, order, tolerance: 0.0, block: nil, valid: true,
    }), &mut env.mem);
    let selector = env.objc.lookup_selector("timerFireMethod:").unwrap();
    let timer: id = msg_class![env; NSTimer timerWithTimeInterval:interval target:object
        selector:selector userInfo:nil repeats:(interval > 0.0)];
    // NSTimer's convenience factory returns +0; CF Create must return +1.
    retain(env, timer);
    release(env, object);
    set_fire_date(env, timer, fire_date);
    timer
}

pub(super) fn set_fire_date(env: &mut Environment, timer: id, fire_date: f64) {
    let date: id = msg_class![env; NSDate dateWithTimeIntervalSinceReferenceDate:fire_date];
    () = msg![env; timer setFireDate:date];
}
pub(super) fn fire_date(env: &mut Environment, timer: id) -> f64 {
    let valid: bool = msg![env; timer isValid];
    if !valid { return 0.0; }
    let date: id = msg![env; timer fireDate];
    msg![env; date timeIntervalSinceReferenceDate]
}
pub(super) fn interval(env: &mut Environment, timer: id) -> f64 {
    if let Some(target) = target(env, timer) { env.objc.require_host_object::<Target>(target).interval }
    else { msg![env; timer timeInterval] }
}
pub(crate) fn order(env: &mut Environment, timer: id) -> CFIndex {
    target(env, timer).map_or(0, |target| env.objc.require_host_object::<Target>(target).order)
}
pub(super) fn get_context(env: &mut Environment, timer: id, out: MutPtr<CFRunLoopTimerContext>) {
    if out.is_null() { return; }
    let target = target(env, timer).expect("CFRunLoopTimerGetContext requires a CF-created timer");
    let context = env.objc.require_host_object::<Target>(target).context;
    env.mem.write(out, context);
}

fn invalidate_target(env: &mut Environment, object: id) {
    let host = env.objc.require_host_object_mut::<Target>(object);
    if !host.valid { return; }
    host.valid = false;
    let (callback, info, block) = (host.context.release, host.context.info, host.block);
    host.context.info = MutVoidPtr::null(); host.block = nil;
    if callback != GuestFunction::null_ptr() { let _: () = callback.call_from_host(env, (info,)); }
    blocks::release_block(env, block.cast_const().cast());
}
/// Called while NSTimer still owns its target, before removing the loop's
/// last reference can deallocate the timer. Release callbacks can reenter.
pub(crate) fn invalidated(env: &mut Environment, timer: id) {
    if let Some(object) = target(env, timer) {
        retain(env, object); invalidate_target(env, object); release(env, object);
    }
}

fn CFRunLoopTimerGetContext(env: &mut Environment, timer: id, out: MutPtr<CFRunLoopTimerContext>) {
    get_context(env, timer, out);
}
fn CFRunLoopTimerGetTypeID(env: &mut Environment) -> CFIndex {
    env.objc.get_known_class("NSTimer", &mut env.mem).to_bits() as CFIndex
}
fn CFRunLoopTimerGetTolerance(env: &mut Environment, timer: id) -> f64 {
    target(env, timer).map_or(0.0, |target| env.objc.require_host_object::<Target>(target).tolerance)
}
fn CFRunLoopTimerSetTolerance(env: &mut Environment, timer: id, tolerance: f64) {
    if let Some(target) = target(env, timer) {
        let interval = env.objc.require_host_object::<Target>(target).interval;
        // A scheduler may fire at the nominal deadline even with tolerance.
        env.objc.require_host_object_mut::<Target>(target).tolerance = if interval > 0.0 {
            tolerance.max(0.0).min(interval / 2.0)
        } else { tolerance.max(0.0) };
    }
}
fn CFRunLoopTimerCreateWithHandler(env: &mut Environment, allocator: CFAllocatorRef,
    fire_date: f64, interval: f64, flags: u32, order: CFIndex, block: id) -> id {
    let block = blocks::copy(env, block.cast_const().cast()).cast_mut().cast();
    let timer = create(env, allocator, fire_date, interval, flags, order,
        GuestFunction::null_ptr(), MutPtr::null());
    let object = target(env, timer).unwrap();
    env.objc.require_host_object_mut::<Target>(object).block = block;
    timer
}

pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(CFRunLoopTimerGetContext(_, _)), export_c_func!(CFRunLoopTimerGetTypeID()),
    export_c_func!(CFRunLoopTimerGetTolerance(_)), export_c_func!(CFRunLoopTimerSetTolerance(_, _)),
    export_c_func!(CFRunLoopTimerCreateWithHandler(_, _, _, _, _, _)),
];
pub const CLASSES: ClassExports = objc_classes! {
(env, this, _cmd);
@implementation _touchHLE_CFTimerTarget: NSObject
- (())timerFireMethod:(CFRunLoopTimerRef)timer {
    let host = env.objc.require_host_object::<Target>(this);
    if !host.valid { return; }
    let (callback, info, block) = (host.callout, host.context.info, host.block);
    if block != nil {
        // Copy across the call: the callback may invalidate its own timer.
        let copied = blocks::copy(env, block.cast_const().cast());
        let invoke = GuestFunction::from_addr_with_thumb_bit(env.mem.read(copied.cast::<u32>() + 3));
        let _: () = invoke.call_from_host(env, (copied, timer));
        blocks::release_block(env, copied);
    } else if callback != GuestFunction::null_ptr() {
        let _: () = callback.call_from_host(env, (timer, info));
    }
}
- (())dealloc {
    invalidate_target(env, this);
    env.objc.dealloc_object(this, &mut env.mem);
}
@end
};
