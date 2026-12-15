/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Host surface/input transport to original UIKit objects. No view classes,
//! layout rules, control skins, gesture recognition or application pages.
use crate::{
    abi::GuestFunction,
    frameworks::{core_graphics::CGPoint, foundation::ns_string},
    objc::{id, msg, msg_class, nil, release, retain, ObjC},
    window::{native_touch::{self, Samples}, Event, FingerId, TextInputEvent},
    Environment,
};
use std::collections::{HashMap, HashSet, VecDeque};
mod contracts;

struct Contact { object: id, path: u8 }
#[derive(Default)]
pub(super) struct State {
    contacts: HashMap<FingerId, Contact>,
    pending: VecDeque<(Event, Samples)>,
    delivering: bool,
    clock_offset: f64,
    keyboard: bool,
    missing_sample_reported: bool,
    window_count: Option<usize>,
}

pub(crate) fn enabled(env: &Environment) -> bool {
    env.dyld.original_providers.owns(&super::uikit::DYLIB)
}

/// Host helpers must enter the original framework too. Calling the Rust HLE
/// helper directly would bypass dyld's provider policy and split UIKit state
/// (notably its per-thread graphics context stack) into two implementations.
pub(crate) fn function(env: &Environment, symbol: &str) -> GuestFunction {
    assert!(enabled(env), "Original UIKit function requested without its provider");
    let image = env.bins.iter().find(|image|
        image.name == super::uikit::DYLIB.path
            || super::uikit::DYLIB.aliases.contains(&image.name.as_str()))
        .expect("Original UIKit provider image is absent");
    let address = *image.dynamic_exports.get(symbol)
        .unwrap_or_else(|| panic!("Original UIKit export is absent: {}", symbol));
    GuestFunction::from_addr_with_thumb_bit(address)
}

pub(crate) fn initialize(env: &mut Environment) {
    let original = enabled(env);
    let uptime = if env.window.is_some() {
        env.on_parent_stack_in_coroutine(move |_, _| native_touch::enable(original))
    } else { None };
    let clock_offset = uptime.map(|uptime| env.startup_time.elapsed().as_secs_f64() - uptime);
    if !original { return; }
    for &symbol in contracts::C_ENTRYPOINTS {
        let _ = function(env, symbol);
    }
    for &(name, meta, method, expected) in contracts::METHODS {
        let class = env.objc.get_known_class(name, &mut env.mem);
        let class = if meta { ObjC::read_isa(class, &env.mem) } else { class };
        let selector = env.objc.register_host_selector(method.into(), &mut env.mem);
        let actual = crate::objc::oldnewios_signature::lookup(env, class, selector);
        assert!(actual.as_ref().is_some_and(|actual|
            contracts::compatible(actual, expected).unwrap_or(false)),
            "Original UIKit transport ABI mismatch: {}{} {} {:?}",
            if meta { "+" } else { "-" }, name, method, actual);
    }
    if let Some(offset) = clock_offset {
        env.framework_state.original_ui.clock_offset = offset;
    }
    log!("[ORIGINAL-UI] original window/input contracts verified; UIKit owns view layout and event dispatch");
}

fn application(env: &mut Environment) -> id {
    msg_class![env; UIApplication sharedApplication]
}

/// Retain the entire snapshot until the backend has finished its callbacks.
/// Early returns from the body still release it; no per-frame autorelease
/// growth and no fabricated UIView/UIApplication host records.
pub(crate) fn with_windows<R>(env: &mut Environment, body: impl FnOnce(&mut Environment, Vec<id>) -> R) -> R {
    let windows = window_snapshot(env);
    let result = body(env, windows.clone());
    for window in windows { release(env, window); }
    result
}

fn window_snapshot(env: &mut Environment) -> Vec<id> {
    if !enabled(env) {
        let windows = env.framework_state.uikit.ui_view.ui_window.windows.clone();
        for &window in &windows { retain(env, window); }
        return windows;
    }
    let app = application(env);
    if app == nil { return Vec::new(); }
    let list: id = msg![env; app windows];
    retain(env, list);
    let count: u32 = msg![env; list count];
    let mut windows = Vec::new();
    for index in 0..count {
        let window: id = msg![env; list objectAtIndex:index];
        if window != nil { retain(env, window); windows.push(window); }
    }
    release(env, list);
    if env.framework_state.original_ui.window_count != Some(windows.len()) {
        env.framework_state.original_ui.window_count = Some(windows.len());
        log!("[ORIGINAL-UI] original UIApplication window count={}", windows.len());
    }
    windows
}

fn first_responder(env: &mut Environment) -> id {
    let window: id = msg_class![env; UIWindow keyWindow];
    msg![env; window firstResponder]
}

pub(crate) fn pump_keyboard(env: &mut Environment) {
    if !enabled(env) || env.window.is_none() { return; }
    let responder = first_responder(env);
    let editable = responder != nil && env.objc.object_has_method_named(&env.mem, responder, "insertText:");
    if editable != env.framework_state.original_ui.keyboard {
        env.framework_state.original_ui.keyboard = editable;
        env.on_parent_stack_in_coroutine(move |window, _| {
            if editable { window.start_text_input(); } else { window.stop_text_input(); }
        });
    }
}

pub(crate) fn text(env: &mut Environment, event: TextInputEvent) {
    let responder = first_responder(env);
    if responder == nil { return; }
    retain(env, responder);
    match event {
        TextInputEvent::Backspace => {
            if env.objc.object_has_method_named(&env.mem, responder, "deleteBackward") {
                () = msg![env; responder deleteBackward];
            }
        }
        TextInputEvent::Text(text) => {
            if env.objc.object_has_method_named(&env.mem, responder, "insertText:") {
                let text = ns_string::from_rust_string(env, text);
                () = msg![env; responder insertText:text]; release(env, text);
            }
        }
        TextInputEvent::Return => {
            if env.objc.object_has_method_named(&env.mem, responder, "insertText:") {
                let text = ns_string::get_static_str(env, "\n");
                () = msg![env; responder insertText:text];
            }
        }
    }
    release(env, responder);
}

pub(crate) fn touch(env: &mut Environment, event: Event) {
    let samples = env.window().native_touch_samples();
    env.framework_state.original_ui.pending.push_back((event, samples));
    if env.framework_state.original_ui.delivering { return; }
    env.framework_state.original_ui.delivering = true;
    while let Some((event, samples)) = env.framework_state.original_ui.pending.pop_front() {
        deliver(env, event, samples);
    }
    env.framework_state.original_ui.delivering = false;
}

fn hit(env: &mut Environment, point: CGPoint, event: id) -> (id, id, CGPoint) {
    with_windows(env, |env, windows| {
        for window in windows.into_iter().rev() {
            let hidden: bool = msg![env; window isHidden]; if hidden { continue; }
            let local: CGPoint = msg![env; window convertPoint:point fromWindow:nil];
            let view: id = msg![env; window hitTest:local withEvent:event];
            if view != nil { retain(env, window); retain(env, view); return (window, view, local); }
        }
        (nil, nil, point)
    })
}

fn deliver(env: &mut Environment, source: Event, samples: Samples) {
    let (phase, points) = match source {
        Event::TouchesDown(points) => (0i32, points),
        Event::TouchesMove(points) => (1, points),
        Event::TouchesUp(points) => (3, points),
        Event::TouchCancelled(finger) => {
            let mut points = HashMap::new(); points.insert(finger, (f32::NAN, f32::NAN)); (4, points)
        }
        _ => return,
    };
    let app = application(env); if app == nil { return; }
    let event: id = msg![env; app _touchesEvent]; if event == nil { return; }
    retain(env, app); retain(env, event);
    let active: Vec<_> = env.framework_state.original_ui.contacts.values().map(|c| c.object).collect();
    for contact in active { () = msg![env; contact setPhase:2i32]; }
    let mut ended = Vec::new(); let mut changed = false;
    let mut event_time = 0.0f64;
    for (finger, (x, y)) in points {
        let mut object = env.framework_state.original_ui.contacts.get(&finger).map_or(nil, |c| c.object);
        if phase != 0 && object == nil { continue; }
        // A cancelled touch has no new SDL point; preserve the original
        // touch's coordinates and tap metadata in that case.
        let sample = samples.get(&finger);
        if phase != 4 && sample.is_none() {
            if !env.framework_state.original_ui.missing_sample_reported {
                env.framework_state.original_ui.missing_sample_reported = true;
                log!("[ORIGINAL-UI] native touch metadata unavailable; no fabricated tap count or contact timestamp");
            }
            continue;
        }
        let point = CGPoint { x, y };
        if phase == 0 {
            if object != nil { continue; }
            let used: HashSet<u8> = env.framework_state.original_ui.contacts.values().map(|c| c.path).collect();
            let path = (0..=u8::MAX).find(|path| !used.contains(path))
                .expect("Original UITouch path identity ABI exhausted");
            let (window, view, local) = hit(env, point, event);
            if view == nil { continue; }
            let first = !env.framework_state.original_ui.contacts.values().map(|c| c.object)
                .collect::<Vec<_>>().into_iter().any(|other| { let target: id = msg![env; other view]; target == view });
            object = msg_class![env; UITouch new];
            () = msg![env; object setWindow:window]; () = msg![env; object setView:view];
            release(env, window); release(env, view);
            () = msg![env; object _setPathIndex:path]; () = msg![env; object _setPathIdentity:path];
            () = msg![env; object _setIsFirstTouchForView:first];
            () = msg![env; object _setLocationInWindow:local resetPrevious:true];
            env.framework_state.original_ui.contacts.insert(finger, Contact { object, path });
        } else if object == nil { continue; }
        if let Some(sample) = sample {
            let time = (sample.uptime + env.framework_state.original_ui.clock_offset).max(0.0);
            event_time = event_time.max(time);
            let kind = sample.kind as i32;
            let taps = sample.taps; let radius = sample.radius; let tolerance = sample.radius_tolerance;
            () = msg![env; object setTimestamp:time]; () = msg![env; object setTapCount:taps];
            () = msg![env; object _setType:kind];
            () = msg![env; object setMajorRadius:radius];
            () = msg![env; object setMajorRadiusTolerance:tolerance];
        }
        if phase != 0 && point.x.is_finite() && point.y.is_finite() {
            let window: id = msg![env; object window];
            let local: CGPoint = msg![env; window convertPoint:point fromWindow:nil];
            () = msg![env; object _setLocationInWindow:local resetPrevious:false];
        }
        () = msg![env; object setPhase:phase];
        if phase == 0 { () = msg![env; event _addTouch:object forDelayedDelivery:false]; }
        if phase >= 3 { ended.push(finger); }
        changed = true;
    }
    if changed {
        if event_time == 0.0 { event_time = env.startup_time.elapsed().as_secs_f64(); }
        () = msg![env; event _setTimestamp:event_time];
        () = msg![env; app sendEvent:event];
    }
    let remaining: Vec<_> = env.framework_state.original_ui.contacts.iter()
        .map(|(&finger, contact)| (finger, contact.object)).collect();
    for (finger, contact) in remaining {
        let actual_phase: i32 = msg![env; contact phase];
        if actual_phase >= 3 && !ended.contains(&finger) { ended.push(finger); }
    }
    for finger in ended {
        if let Some(contact) = env.framework_state.original_ui.contacts.remove(&finger) {
            let object = contact.object;
            () = msg![env; event _removeTouch:object]; release(env, object);
        }
    }
    release(env, event); release(env, app);
}
