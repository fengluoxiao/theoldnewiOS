/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Version-zero sources execute on the thread which owns the registered loop.
use super::*;
use crate::frameworks::foundation::ns_run_loop::NSRunLoopHostObject;

pub(super) fn contains(env: &mut Environment, rl: CFRunLoopRef, source: CFRunLoopSourceRef, mode: CFRunLoopMode) -> bool {
    if rl == nil || source == nil { return false; }
    let registrations = env.objc.borrow::<CFRunLoopSourceHostObject>(source).registrations.clone();
    registrations.iter()
        .any(|&(loop_, registered)| loop_ == rl && mode_equal(env, registered, mode))
}
fn mode_equal(env: &mut Environment, a: CFRunLoopMode, b: CFRunLoopMode) -> bool {
    a == b || (a != nil && b != nil && oldnewios_driver::mode_name(env, a) == oldnewios_driver::mode_name(env, b))
}
pub(super) fn add(env: &mut Environment, rl: CFRunLoopRef, source: CFRunLoopSourceRef, mode: CFRunLoopMode) {
    if rl == nil || source == nil || mode == nil || !CFRunLoopSourceIsValid(env, source) || contains(env, rl, source, mode) { return; }
    oldnewios_driver::register_mode(env, rl, mode);
    // Each mode registration owns one source and mode reference. The loop's
    // unique source list is only an index; it must not deliver twice per tick.
    CFRetain(env, source);
    CFRetain(env, mode);
    env.objc.borrow_mut::<CFRunLoopSourceHostObject>(source).registrations.push((rl, mode));
    let list = &mut env.objc.borrow_mut::<NSRunLoopHostObject>(rl).sources;
    if !list.contains(&source) { list.push(source); }
    let host = env.objc.borrow::<CFRunLoopSourceHostObject>(source);
    let (callback, info) = (host.schedule, host.info);
    if callback != GuestFunction::null_ptr() {
        // The scheduling callback may invalidate/remove its own source.
        CFRetain(env, source);
        let _: () = callback.call_from_host(env, (info, rl, mode));
        CFRelease(env, source);
    }
}
pub(super) fn remove(env: &mut Environment, rl: CFRunLoopRef, source: CFRunLoopSourceRef, mode: CFRunLoopMode) {
    if rl == nil || source == nil { return; }
    let registrations = env.objc.borrow::<CFRunLoopSourceHostObject>(source).registrations.clone();
    let position = registrations.iter()
        .position(|&(loop_, registered)| loop_ == rl && mode_equal(env, registered, mode));
    let Some(position) = position else { return; };
    let (_, registered) = env.objc.borrow_mut::<CFRunLoopSourceHostObject>(source).registrations.remove(position);
    if !env.objc.borrow::<CFRunLoopSourceHostObject>(source).registrations.iter().any(|&(loop_, _)| loop_ == rl) {
        env.objc.borrow_mut::<NSRunLoopHostObject>(rl).sources.retain(|&item| item != source);
    }
    let host = env.objc.borrow::<CFRunLoopSourceHostObject>(source);
    let (callback, info) = (host.cancel, host.info);
    if callback != GuestFunction::null_ptr() {
        let _: () = callback.call_from_host(env, (info, rl, registered));
    }
    CFRelease(env, registered);
    CFRelease(env, source);
}
pub(super) fn invalidate(env: &mut Environment, source: CFRunLoopSourceRef) {
    if source == nil { return; }
    CFRetain(env, source);
    let host = env.objc.borrow_mut::<CFRunLoopSourceHostObject>(source);
    host.valid = false;
    host.signaled = false;
    let registrations = host.registrations.clone();
    for (rl, mode) in registrations { remove(env, rl, source, mode); }
    CFRelease(env, source);
}
pub(crate) fn service(env: &mut Environment, rl: CFRunLoopRef) {
    let mut sources = env.objc.borrow::<NSRunLoopHostObject>(rl).sources.clone();
    sources.sort_by_key(|&source| env.objc.borrow::<CFRunLoopSourceHostObject>(source).order);
    for &source in &sources { CFRetain(env, source); }
    for source in sources {
        let registrations = env.objc.borrow::<CFRunLoopSourceHostObject>(source).registrations.clone();
        let active = registrations.into_iter().any(|(loop_, mode)| loop_ == rl && oldnewios_driver::matches(env, rl, mode));
        let host = env.objc.borrow_mut::<CFRunLoopSourceHostObject>(source);
        let callback = if host.valid && host.signaled && active {
            // Consume before calling. Re-signalling during the call requests
            // another iteration; it cannot recurse or lose the next signal.
            host.signaled = false;
            Some((host.perform, host.info))
        } else { None };
        if let Some((perform, info)) = callback {
            if perform != GuestFunction::null_ptr() {
                oldnewios_driver::handled_source(env, rl);
                let _: () = perform.call_from_host(env, (info,));
            }
        }
        CFRelease(env, source);
    }
}
