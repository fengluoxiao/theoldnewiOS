/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Mode and callback transport for the interpreter's thread-owned event loop.
//! This schedules original framework callbacks; it does not lay out UIKit.
use super::*;
use crate::{frameworks::foundation::ns_run_loop::{self, NSRunLoopHostObject},
    libc::blocks, objc::{release, retain}};
use std::{collections::{BTreeSet, HashMap, VecDeque}, time::Instant};

#[derive(Default)]
struct Frame { mode: String, stopped: bool, handled: bool, waiting: bool, woken: bool }
struct PendingBlock { modes: BTreeSet<String>, block: id }
pub(crate) struct LoopState {
    frames: Vec<Frame>,
    known: BTreeSet<String>,
    common: BTreeSet<String>,
    observers: Vec<id>,
    timer_modes: HashMap<id, BTreeSet<String>>,
    blocks: VecDeque<PendingBlock>,
    owner: Option<usize>,
}
impl Default for LoopState {
    fn default() -> Self {
        Self { frames: Vec::new(), known: [kCFRunLoopDefaultMode.into()].into(),
            common: [kCFRunLoopDefaultMode.into()].into(), observers: Vec::new(),
            timer_modes: HashMap::new(), blocks: VecDeque::new(), owner: None }
    }
}
fn state(env: &Environment, rl: id) -> &LoopState { &env.objc.require_host_object::<NSRunLoopHostObject>(rl).driver }
fn state_mut(env: &mut Environment, rl: id) -> &mut LoopState { &mut env.objc.require_host_object_mut::<NSRunLoopHostObject>(rl).driver }
fn canonical(value: String) -> String {
    match value.as_str() {
        "NSDefaultRunLoopMode" => kCFRunLoopDefaultMode.into(),
        "NSRunLoopCommonModes" => kCFRunLoopCommonModes.into(),
        _ => value,
    }
}
pub(crate) fn mode_name(env: &mut Environment, mode: id) -> String {
    assert!(mode != nil, "A run loop mode must not be nil");
    canonical(ns_string::to_rust_string(env, mode).into_owned())
}
pub(crate) fn current_name(env: &Environment, rl: id) -> Option<String> {
    state(env, rl).frames.last().map(|frame| frame.mode.clone())
}
pub(crate) fn enter(env: &mut Environment, rl: id, mode: id) {
    let mode = mode_name(env, mode);
    assert_ne!(mode, kCFRunLoopCommonModes, "Common modes is a registration set, not an executable mode");
    let owner = env.current_thread;
    let state = state_mut(env, rl);
    assert!(state.owner.is_none_or(|thread| thread == owner), "Run loop executed on a different thread");
    state.owner = Some(owner);
    state.known.insert(mode.clone());
    state.frames.push(Frame { mode, ..Default::default() });
    notify(env, rl, kCFRunLoopEntry);
}
pub(crate) fn leave(env: &mut Environment, rl: id) {
    notify(env, rl, kCFRunLoopExit);
    state_mut(env, rl).frames.pop().expect("Unbalanced run loop invocation");
}
pub(crate) fn stop(env: &mut Environment, rl: id) {
    if rl != nil { if let Some(frame) = state_mut(env, rl).frames.last_mut() { frame.stopped = true; } }
    wake(env, rl);
}
pub(crate) fn wake(env: &mut Environment, rl: id) {
    if rl == nil { return; }
    let state = state_mut(env, rl);
    let owner = state.owner;
    let waiting = if let Some(frame) = state.frames.last_mut() { frame.woken = true; frame.waiting } else { false };
    if waiting { if let Some(owner) = owner {
        use crate::environment::ThreadBlock;
        if matches!(env.threads[owner].blocked_by, ThreadBlock::Sleeping(_)) {
            env.threads[owner].blocked_by = ThreadBlock::NotBlocked;
        }
    } }
}
pub(crate) fn take_wakeup(env: &mut Environment, rl: id) -> bool {
    state_mut(env, rl).frames.last_mut().is_some_and(|frame| std::mem::take(&mut frame.woken))
}
pub(crate) fn stopped(env: &Environment, rl: id) -> bool {
    state(env, rl).frames.last().is_some_and(|frame| frame.stopped)
}
pub(crate) fn handled_source(env: &mut Environment, rl: id) {
    if let Some(frame) = state_mut(env, rl).frames.last_mut() { frame.handled = true; }
}
pub(crate) fn source_handled(env: &Environment, rl: id) -> bool {
    state(env, rl).frames.last().is_some_and(|frame| frame.handled)
}
fn matches_name(state: &LoopState, mode: &str) -> bool {
    let active = state.frames.last().map_or(kCFRunLoopDefaultMode, |frame| frame.mode.as_str());
    mode == active || (mode == kCFRunLoopCommonModes && state.common.contains(active))
}
pub(crate) fn matches(env: &mut Environment, rl: id, mode: id) -> bool {
    let mode = mode_name(env, mode); matches_name(state(env, rl), &mode)
}
pub(crate) fn register_mode(env: &mut Environment, rl: id, mode: id) {
    let mode = mode_name(env, mode); state_mut(env, rl).known.insert(mode);
}
pub(crate) fn add_timer_mode(env: &mut Environment, rl: id, timer: id, mode: id) {
    let mode = mode_name(env, mode);
    let state = state_mut(env, rl); state.known.insert(mode.clone());
    state.timer_modes.entry(timer).or_default().insert(mode);
}
pub(crate) fn forget_timer(env: &mut Environment, rl: id, timer: id) {
    state_mut(env, rl).timer_modes.remove(&timer);
}
pub(crate) fn timer_active(env: &Environment, rl: id, timer: id) -> bool {
    state(env, rl).timer_modes.get(&timer).is_some_and(|modes|
        modes.iter().any(|mode| matches_name(state(env, rl), mode)))
}
pub(crate) fn next_timer_due(env: &Environment, rl: id) -> Option<Instant> {
    env.objc.require_host_object::<NSRunLoopHostObject>(rl).timers.iter().filter(|&&timer| timer_active(env, rl, timer))
        .filter_map(|&timer| crate::frameworks::foundation::ns_timer::next_fire_time(env, timer)).min()
}
pub(super) fn contains_timer(env: &mut Environment, rl: id, timer: id, mode: id) -> bool {
    if rl == nil || timer == nil || mode == nil { return false; }
    let mode = mode_name(env, mode);
    state(env, rl).timer_modes.get(&timer).is_some_and(|modes| modes.contains(&mode))
}
pub(super) fn remove_timer(env: &mut Environment, rl: id, timer: id, mode: id) {
    if !contains_timer(env, rl, timer, mode) { return; }
    let mode = mode_name(env, mode);
    let modes = state_mut(env, rl).timer_modes.get_mut(&timer).unwrap();
    modes.remove(&mode);
    if modes.is_empty() {
        // Removing a timer from a loop does not invalidate it. It may be added
        // again, with its original fire date and context still intact.
        crate::frameworks::foundation::ns_timer::set_run_loop(env, timer, nil);
        ns_run_loop::remove_timer(env, rl, timer);
    }
}

#[derive(Clone, Copy, Default)]
#[repr(C)]
pub struct CFRunLoopObserverContext {
    version: CFIndex, info: MutVoidPtr, retain: GuestFunction,
    release: GuestFunction, copy_description: GuestFunction,
}
unsafe impl SafeRead for CFRunLoopObserverContext {}
const _: [(); 20] = [(); std::mem::size_of::<CFRunLoopObserverContext>()];
struct Observer {
    activities: u32, repeats: bool, order: CFIndex, callout: GuestFunction,
    context: CFRunLoopObserverContext, valid: bool, firing: bool,
    registrations: Vec<(id, id)>, block: id,
}
impl HostObject for Observer {}
pub(super) fn create_observer(env: &mut Environment, allocator: CFAllocatorRef,
    activities: u32, repeats: bool, order: CFIndex, callout: GuestFunction,
    context: MutPtr<CFRunLoopObserverContext>) -> id {
    assert!(allocator == kCFAllocatorDefault || env.mem.read(allocator).is_system_default());
    let mut context = if context.is_null() { CFRunLoopObserverContext::default() } else { env.mem.read(context) };
    assert_eq!(context.version, 0, "Unsupported CFRunLoopObserver context version");
    if context.retain != GuestFunction::null_ptr() { context.info = context.retain.call_from_host(env, (context.info,)); }
    let class = env.objc.get_known_class("_touchHLE_CFRunLoopObserver", &mut env.mem);
    env.objc.alloc_object(class, Box::new(Observer { activities, repeats, order, callout,
        context, valid: true, firing: false, registrations: Vec::new(), block: nil }), &mut env.mem)
}
pub(super) fn contains_observer(env: &mut Environment, rl: id, observer: id, mode: id) -> bool {
    if rl == nil || observer == nil || mode == nil { return false; }
    let name = mode_name(env, mode);
    env.objc.require_host_object::<Observer>(observer).registrations.clone().iter()
        .any(|&(loop_, registered)| loop_ == rl && mode_name(env, registered) == name)
}
pub(super) fn add_observer(env: &mut Environment, rl: id, observer: id, mode: id) {
    if rl == nil || observer == nil || mode == nil || !observer_valid(env, observer)
        || contains_observer(env, rl, observer, mode) { return; }
    if env.objc.require_host_object::<Observer>(observer).registrations.iter().any(|&(loop_, _)| loop_ != rl) {
        log!("CFRunLoopObserver belongs to another thread's loop"); return;
    }
    let name = mode_name(env, mode); state_mut(env, rl).known.insert(name);
    retain(env, observer); retain(env, mode);
    env.objc.require_host_object_mut::<Observer>(observer).registrations.push((rl, mode));
    let list = &mut state_mut(env, rl).observers;
    if !list.contains(&observer) { list.push(observer); }
}
pub(super) fn remove_observer(env: &mut Environment, rl: id, observer: id, mode: id) {
    if rl == nil || observer == nil || mode == nil { return; }
    let name = mode_name(env, mode);
    let registrations = env.objc.require_host_object::<Observer>(observer).registrations.clone();
    let Some(index) = registrations.iter().position(|&(loop_, registered)|
        loop_ == rl && mode_name(env, registered) == name) else { return; };
    let (_, registered) = env.objc.require_host_object_mut::<Observer>(observer).registrations.remove(index);
    if !env.objc.require_host_object::<Observer>(observer).registrations.iter().any(|&(loop_, _)| loop_ == rl) {
        state_mut(env, rl).observers.retain(|&item| item != observer);
    }
    release(env, registered); release(env, observer);
}
pub(super) fn invalidate_observer(env: &mut Environment, observer: id) {
    if observer == nil || !observer_valid(env, observer) { return; }
    retain(env, observer);
    let host = env.objc.require_host_object_mut::<Observer>(observer);
    host.valid = false;
    let (callback, info, block, registrations) =
        (host.context.release, host.context.info, host.block, host.registrations.clone());
    host.context.info = MutVoidPtr::null(); host.block = nil;
    for (rl, mode) in registrations { remove_observer(env, rl, observer, mode); }
    if callback != GuestFunction::null_ptr() { let _: () = callback.call_from_host(env, (info,)); }
    blocks::release_block(env, block.cast_const().cast());
    release(env, observer);
}
pub(super) fn observer_valid(env: &Environment, observer: id) -> bool { observer != nil && env.objc.require_host_object::<Observer>(observer).valid }
pub(super) fn observer_activities(env: &Environment, observer: id) -> u32 { env.objc.require_host_object::<Observer>(observer).activities }
pub(super) fn observer_repeats(env: &Environment, observer: id) -> bool { env.objc.require_host_object::<Observer>(observer).repeats }
pub(super) fn observer_order(env: &Environment, observer: id) -> CFIndex { env.objc.require_host_object::<Observer>(observer).order }

pub(crate) fn notify(env: &mut Environment, rl: id, activity: u32) {
    let mut observers = state(env, rl).observers.clone();
    observers.sort_by_key(|&observer| env.objc.require_host_object::<Observer>(observer).order);
    // Own the whole snapshot before any callback can remove another observer.
    for &observer in &observers { retain(env, observer); }
    for observer in observers {
        let host = env.objc.require_host_object::<Observer>(observer);
        let eligible = host.valid && !host.firing && host.activities & activity != 0;
        let registrations = host.registrations.clone();
        if eligible && registrations.into_iter().any(|(loop_, mode)| loop_ == rl && matches(env, rl, mode)) {
            let host = env.objc.require_host_object_mut::<Observer>(observer);
            host.firing = true;
            let (callback, info, block, repeats) = (host.callout, host.context.info, host.block, host.repeats);
            if block != nil {
                let copy = blocks::copy(env, block.cast_const().cast());
                let invoke = GuestFunction::from_addr_with_thumb_bit(env.mem.read(copy.cast::<u32>() + 3));
                let _: () = invoke.call_from_host(env, (copy, observer, activity));
                blocks::release_block(env, copy);
            } else if callback != GuestFunction::null_ptr() {
                let _: () = callback.call_from_host(env, (observer, activity, info));
            }
            // Like CF, one-shot invalidation happens after callback completion;
            // firing prevents a nested loop from invoking this observer again.
            if !repeats { invalidate_observer(env, observer); }
            env.objc.require_host_object_mut::<Observer>(observer).firing = false;
        }
        release(env, observer);
    }
}
pub(crate) fn waiting(env: &mut Environment, rl: id, value: bool) {
    if let Some(frame) = state_mut(env, rl).frames.last_mut() { frame.waiting = value; }
}
pub(super) fn is_waiting(env: &Environment, rl: id) -> bool {
    rl != nil && state(env, rl).frames.last().is_some_and(|frame| frame.waiting)
}
pub(super) fn copy_mode(env: &mut Environment, rl: id) -> id {
    current_name(env, rl).map_or(nil, |mode| ns_string::from_rust_string(env, mode))
}
pub(super) fn copy_modes(env: &mut Environment, rl: id) -> id {
    let modes: Vec<_> = state(env, rl).known.iter().filter(|m| m.as_str() != kCFRunLoopCommonModes).cloned().collect();
    let array: id = msg_class![env; NSMutableArray new];
    for mode in modes { let value = ns_string::from_rust_string(env, mode); () = msg![env; array addObject:value]; release(env, value); }
    array
}
fn CFRunLoopAddCommonMode(env: &mut Environment, rl: id, mode: id) {
    let mode = mode_name(env, mode);
    if mode == kCFRunLoopCommonModes { return; }
    let state = state_mut(env, rl); state.known.insert(mode.clone()); state.common.insert(mode);
}
fn CFRunLoopGetTypeID(env: &mut Environment) -> CFIndex {
    env.objc.get_known_class("NSRunLoop", &mut env.mem).to_bits() as CFIndex
}
fn CFRunLoopSourceGetTypeID(env: &mut Environment) -> CFIndex {
    env.objc.get_known_class("_touchHLE_CFRunLoopSource", &mut env.mem).to_bits() as CFIndex
}
fn CFRunLoopGetNextTimerFireDate(env: &mut Environment, rl: id, mode: id) -> f64 {
    let name = mode_name(env, mode);
    let timers: Vec<_> = state(env, rl).timer_modes.iter().filter(|(_, modes)|
        modes.contains(&name) || (modes.contains(kCFRunLoopCommonModes) && state(env, rl).common.contains(&name)))
        .map(|(&timer, _)| timer).collect();
    timers.into_iter().map(|timer| super::super::cf_run_loop_timer::fire_date(env, timer))
        .reduce(f64::min).unwrap_or(0.0)
}
fn CFRunLoopObserverGetTypeID(env: &mut Environment) -> CFIndex {
    env.objc.get_known_class("_touchHLE_CFRunLoopObserver", &mut env.mem).to_bits() as CFIndex
}
fn CFRunLoopObserverGetContext(env: &mut Environment, observer: id, out: MutPtr<CFRunLoopObserverContext>) {
    if !out.is_null() { let context = env.objc.require_host_object::<Observer>(observer).context; env.mem.write(out, context); }
}
fn CFRunLoopObserverCreateWithHandler(env: &mut Environment, allocator: CFAllocatorRef,
    activities: u32, repeats: bool, order: CFIndex, block: id) -> id {
    let block = blocks::copy(env, block.cast_const().cast()).cast_mut().cast();
    let observer = create_observer(env, allocator, activities, repeats, order, GuestFunction::null_ptr(), MutPtr::null());
    env.objc.require_host_object_mut::<Observer>(observer).block = block;
    observer
}
fn CFRunLoopPerformBlock(env: &mut Environment, rl: id, mode: id, block: id) {
    if rl == nil || mode == nil || block == nil { return; }
    let string_class = env.objc.get_known_class("NSString", &mut env.mem);
    let is_string: bool = msg![env; mode isKindOfClass:string_class];
    let mut modes = BTreeSet::new();
    if is_string { modes.insert(mode_name(env, mode)); } else {
        let values: id = msg![env; mode allObjects]; let count: u32 = msg![env; values count];
        for index in 0..count { let value: id = msg![env; values objectAtIndex:index]; modes.insert(mode_name(env, value)); }
    }
    if modes.is_empty() { return; }
    let block = blocks::copy(env, block.cast_const().cast()).cast_mut().cast();
    let state = state_mut(env, rl); state.known.extend(modes.iter().cloned());
    state.blocks.push_back(PendingBlock { modes, block });
}
pub(crate) fn enqueue_block(env:&mut Environment,rl:id,modes:id,block:id){
    CFRunLoopPerformBlock(env,rl,modes,block);
}
pub(crate) fn perform_blocks(env: &mut Environment, rl: id) {
    // Detach only matching entries. A callback's newly queued block is left
    // for a later drain; unmatched modes keep their original ordering.
    let pending = std::mem::take(&mut state_mut(env, rl).blocks);
    let (mut ready, mut waiting) = (Vec::new(), VecDeque::new());
    for entry in pending {
        if entry.modes.iter().any(|mode| matches_name(state(env, rl), mode)) { ready.push(entry.block); }
        else { waiting.push_back(entry); }
    }
    state_mut(env, rl).blocks = waiting;
    for block in ready { blocks::invoke(env, block); blocks::release_block(env, block.cast_const().cast()); }
}
pub(crate) fn has_work(env: &mut Environment, rl: id) -> bool {
    let host = env.objc.require_host_object::<NSRunLoopHostObject>(rl);
    if !host.ports.is_empty() || host.audio_queues.len() + host.audio_units.len() != 0
        || host.timers.iter().any(|&timer| timer_active(env, rl, timer))
        || state(env, rl).blocks.iter().any(|entry| entry.modes.iter().any(|mode| matches_name(state(env, rl), mode))) { return true; }
    let sources = host.sources.clone();
    for source in sources {
        let host = env.objc.borrow::<CFRunLoopSourceHostObject>(source);
        if host.valid && host.registrations.clone().into_iter().any(|(loop_, mode)| loop_ == rl && matches(env, rl, mode)) { return true; }
    }
    // UIKit's host input/display channel is a persistent main-loop source.
    env.current_thread == 0 && env.window.is_some()
}

pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(CFRunLoopAddCommonMode(_, _)), export_c_func!(CFRunLoopPerformBlock(_, _, _)),
    export_c_func!(CFRunLoopGetTypeID()), export_c_func!(CFRunLoopSourceGetTypeID()),
    export_c_func!(CFRunLoopGetNextTimerFireDate(_, _)),
    export_c_func!(CFRunLoopObserverGetTypeID()), export_c_func!(CFRunLoopObserverGetContext(_, _)),
    export_c_func!(CFRunLoopObserverCreateWithHandler(_, _, _, _, _)),
];
pub const CLASSES: ClassExports = objc_classes! {
(env, this, _cmd);
@implementation _touchHLE_CFRunLoopObserver: NSObject
- (())dealloc {
    let host = env.objc.require_host_object_mut::<Observer>(this);
    let (valid, callback, info, block) = (host.valid, host.context.release, host.context.info, host.block);
    host.valid = false; host.block = nil; host.context.info = MutVoidPtr::null();
    if valid && callback != GuestFunction::null_ptr() { let _: () = callback.call_from_host(env, (info,)); }
    blocks::release_block(env, block.cast_const().cast());
    env.objc.dealloc_object(this, &mut env.mem);
}
@end
};
