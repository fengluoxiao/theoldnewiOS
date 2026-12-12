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

pub(super) fn after_layout(env: &mut Environment) {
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
