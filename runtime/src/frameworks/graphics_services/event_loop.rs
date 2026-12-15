/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! The GS event loop consumes the same host-backed thread loop as CF. Old
//! display-server ports are not opened, and no application launch is faked.
use crate::{abi::GuestFunction, dyld::{export_c_func, FunctionExports},
    frameworks::{core_foundation::cf_run_loop::oldnewios_driver as driver,
        foundation::{ns_run_loop, ns_string}},
    objc::{id, msg_class, nil, release, retain}, Environment};

#[derive(Default)]
pub(super) struct State {
    initialized: bool,
    extension: bool,
    event_callback: GuestFunction,
    modes: Vec<id>,
    stop_modal: bool,
}
fn current_loop(env: &mut Environment) -> id { msg_class![env; NSRunLoop currentRunLoop] }
fn initialize(env: &mut Environment, extension: bool) {
    if env.framework_state.graphics_services.events.initialized { return; }
    let rl = current_loop(env);
    let mode = ns_string::get_static_str(env, ns_run_loop::NSDefaultRunLoopMode);
    driver::register_mode(env, rl, mode);
    retain(env, mode);
    let state = &mut env.framework_state.graphics_services.events;
    state.initialized = true; state.extension = extension; state.modes.push(mode);
    log!("[ORIGINAL-UI] GS event loop attached to host input/display channel; extension={}", extension);
}
fn GSEventInitialize(env: &mut Environment, _register_purple: bool) { initialize(env, false); }
fn GSEventInitializeAsExtension(env: &mut Environment) { initialize(env, true); }
fn GSEventRegisterEventCallBack(env: &mut Environment, callback: GuestFunction) {
    env.framework_state.graphics_services.events.event_callback = callback;
}
fn GSEventPushRunLoopMode(env: &mut Environment, mode: id) {
    if mode == nil { return; }
    let rl = current_loop(env);
    driver::register_mode(env, rl, mode);
    retain(env, mode); env.framework_state.graphics_services.events.modes.push(mode);
    // The enclosing GS loop selects the new top mode after the current CF
    // invocation unwinds. This does not stop another nested invocation.
    driver::stop(env, rl);
}
fn GSEventPopRunLoopMode(env: &mut Environment, mode: id) {
    let top = env.framework_state.graphics_services.events.modes.last().copied();
    if let Some(top) = top {
        if mode != nil && driver::mode_name(env, mode) == driver::mode_name(env, top) {
            env.framework_state.graphics_services.events.modes.pop(); release(env, top);
        }
    }
    let rl = current_loop(env); driver::stop(env, rl);
}
fn GSEventStopModal(env: &mut Environment) {
    env.framework_state.graphics_services.events.stop_modal = true;
    let rl = current_loop(env); driver::stop(env, rl);
}
fn GSEventRunModal(env: &mut Environment, disallow_restart: bool) {
    initialize(env, false);
    let rl = current_loop(env);
    loop {
        if disallow_restart && env.framework_state.graphics_services.events.stop_modal { break; }
        let mode = env.framework_state.graphics_services.events.modes.last().copied()
            .expect("GS event loop has no run loop mode");
        retain(env, mode);
        ns_run_loop::run_mode(env, rl, mode, false, None, false);
        release(env, mode);
    }
    env.framework_state.graphics_services.events.stop_modal = false;
}
fn GSEventRun(env: &mut Environment) { GSEventRunModal(env, false); }

pub(super) const FUNCTIONS: FunctionExports = &[
    export_c_func!(GSEventInitialize(_)), export_c_func!(GSEventInitializeAsExtension()),
    export_c_func!(GSEventRegisterEventCallBack(_)), export_c_func!(GSEventPushRunLoopMode(_)),
    export_c_func!(GSEventPopRunLoopMode(_)), export_c_func!(GSEventRunModal(_)),
    export_c_func!(GSEventRun()), export_c_func!(GSEventStopModal()),
];
