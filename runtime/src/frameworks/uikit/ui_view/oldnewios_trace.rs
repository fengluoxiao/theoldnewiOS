/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Opt-in, bounded view-tree diagnostics at the first real input event.
use super::UIViewHostObject;
use crate::frameworks::core_graphics::{CGFloat, CGRect};
use crate::objc::{id, msg, nil, ObjC};
use crate::Environment;
use std::sync::{
    atomic::{AtomicUsize, Ordering},
    LazyLock, Mutex,
};
use std::time::{Duration, Instant};

// Per guest, without invoking getters on the guest or reading label contents.
#[derive(Default)]
pub(super) struct Summary {
    enabled: Option<bool>,
    last: Option<Instant>,
    remaining: Option<u8>,
    previous: String,
}

fn summarize(env: &mut Environment) {
    let state = &mut env.framework_state.uikit.ui_view.summary;
    if !*state.enabled.get_or_insert_with(|| std::env::var_os("OLDNEWIOS_TRACE_UI_SUMMARY").is_some())
        || state.remaining == Some(0)
        || state.last.is_some_and(|t| t.elapsed() < Duration::from_secs(1))
    {
        return;
    }
    state.last = Some(Instant::now());
    let mut stack = env.framework_state.uikit.ui_view.ui_window.windows.clone();
    // Include the last attached window child even if a large list exhausts
    // the traversal limit. No guest accessors, labels or track data.
    let front = stack.iter().rev().find_map(|&window| {
        let view = *env.objc.borrow::<UIViewHostObject>(window).subviews.last()?;
        env.objc.try_get_class_name(ObjC::read_isa(view, &env.mem)).map(str::to_owned)
    }).unwrap_or_default();
    let mut count = 0;
    let mut tab_buttons = 0;
    let mut controllers = Vec::new();
    while let Some(view) = stack.pop() {
        if count >= 512 { break; }
        count += 1;
        let h = env.objc.borrow::<UIViewHostObject>(view);
        if env.objc.try_get_class_name(ObjC::read_isa(view, &env.mem))
            .is_some_and(|name| name.ends_with("TabBarButton")) {
            tab_buttons += 1;
        }
        let controller = h.view_controller;
        if controller != nil && controllers.len() < 14 {
            let class = ObjC::read_isa(controller, &env.mem);
            if let Some(name) = env.objc.try_get_class_name(class) {
                controllers.push(name.to_owned());
            }
        }
        stack.extend(h.subviews.iter().rev().take(512 - count).copied());
    }
    let entry = format!("views={} tab_buttons={} last_window_child={} controllers={}",
        count, tab_buttons, front, controllers.join(">"));
    let state = &mut env.framework_state.uikit.ui_view.summary;
    if entry != state.previous {
        log!("[UI-SUMMARY] {}", entry);
        state.previous = entry;
        *state.remaining.get_or_insert(32) -= 1;
    }
}

pub(super) fn after_layout(env: &mut Environment) {
    summarize(env);
    static ENABLED: LazyLock<bool> =
        LazyLock::new(|| std::env::var_os("OLDNEWIOS_TRACE_LAYOUT_TREES").is_some());
    static STATE: Mutex<(usize, Option<Instant>)> = Mutex::new((0, None));
    if !*ENABLED {
        return;
    }
    {
        let mut state = STATE.lock().unwrap();
        if state.0 >= 32
            || state
                .1
                .is_some_and(|last| last.elapsed() < Duration::from_secs(1))
        {
            return;
        }
        state.0 += 1;
        state.1 = Some(Instant::now());
        log!("[LAYOUT-TREE] pass={}", state.0);
    }
    let windows = env.framework_state.uikit.ui_view.ui_window.windows.clone();
    let mut remaining = 128;
    for window in windows {
        walk(env, window, 0, &mut remaining);
    }
}

pub(super) fn on_touch(env: &mut Environment) {
    static ENABLED: LazyLock<bool> =
        LazyLock::new(|| std::env::var_os("OLDNEWIOS_TRACE_VIEWS").is_some());
    static DUMPED: AtomicUsize = AtomicUsize::new(0);
    if !*ENABLED || DUMPED.fetch_add(1, Ordering::Relaxed) >= 3 {
        return;
    }
    let windows = env.framework_state.uikit.ui_view.ui_window.windows.clone();
    let mut remaining = 128;
    for window in windows {
        walk(env, window, 0, &mut remaining);
    }
}

fn walk(env: &mut Environment, view: id, depth: usize, remaining: &mut usize) {
    if view == nil || depth > 20 || *remaining == 0 {
        return;
    }
    *remaining -= 1;
    let name = env
        .objc
        .get_class_name(ObjC::read_isa(view, &env.mem))
        .to_owned();
    let (subviews, interactive, controller) = {
        let host = env.objc.borrow::<UIViewHostObject>(view);
        (
            host.subviews.clone(),
            host.user_interaction_enabled,
            host.view_controller,
        )
    };
    let controller = if controller == nil {
        String::new()
    } else {
        env.objc
            .get_class_name(ObjC::read_isa(controller, &env.mem))
            .to_owned()
    };
    let frame: CGRect = msg![env; view frame];
    let bounds: CGRect = msg![env; view bounds];
    let hidden: bool = msg![env; view isHidden];
    let alpha: CGFloat = msg![env; view alpha];
    log!("[VIEW-TREE] depth={depth} view={view:?} class={name} controller={controller} frame={frame:?} bounds={bounds:?} hidden={hidden} alpha={alpha} interactive={interactive}");
    let button = env.objc.get_known_class("UIButton", &mut env.mem);
    if env
        .objc
        .class_is_subclass_of(ObjC::read_isa(view, &env.mem), button)
    {
        use crate::frameworks::uikit::ui_geometry::UIEdgeInsets;
        let content: UIEdgeInsets = msg![env;view contentEdgeInsets];
        let title: UIEdgeInsets = msg![env;view titleEdgeInsets];
        let image: UIEdgeInsets = msg![env;view imageEdgeInsets];
        log!("[BUTTON-GEOMETRY] view={view:?} content={content:?} title={title:?} image={image:?}");
    }
    for child in subviews {
        walk(env, child, depth + 1, remaining);
    }
}
