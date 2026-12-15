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
    geometry_last: Option<Instant>,
    geometry_remaining: Option<u8>,
    geometry_previous: String,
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

pub(crate) fn after_display(env: &mut Environment) {
    let state = &mut env.framework_state.uikit.ui_view.summary;
    if !*state.enabled.get_or_insert_with(|| std::env::var_os("OLDNEWIOS_TRACE_UI_SUMMARY").is_some())
        || state.geometry_remaining == Some(0)
        || state.geometry_last.is_some_and(|time| time.elapsed() < Duration::from_secs(3))
    {
        return;
    }
    state.geometry_last = Some(Instant::now());
    let mut stack = env.framework_state.uikit.ui_view.ui_window.windows.iter()
        .map(|&window| (env.objc.borrow::<UIViewHostObject>(window).layer, false, 1.0f32))
        .collect::<Vec<_>>();
    let mut rows = Vec::new();
    let mut visited = 0;
    while let Some((layer, ancestor_hidden, ancestor_alpha)) = stack.pop() {
        if visited >= 512 { break; }
        if layer == nil { continue; }
        visited += 1;
        let (delegate, parent, children) = crate::frameworks::core_animation::ca_layer::oldnewios_diagnostics::links(env, layer);
        let name = if delegate == nil {
            env.objc.try_get_class_name(ObjC::read_isa(layer, &env.mem)).unwrap_or("?")
        } else {
            env.objc.try_get_class_name(ObjC::read_isa(delegate, &env.mem)).unwrap_or("?")
        };
        let geometry = crate::frameworks::core_animation::ca_layer::oldnewios_diagnostics::snapshot(env, layer);
        let hidden = ancestor_hidden || geometry.hidden;
        let alpha = ancestor_alpha * geometry.alpha;
        // Visit frontmost descendants first. Hidden subtrees do not paint;
        // keeping their root is enough to show why that content is absent.
        if !hidden && alpha > 0.001 {
            stack.extend(children.iter().map(|&child| (child, hidden, alpha)));
        }
        if !children.is_empty() || hidden || alpha <= 0.001 || geometry.mask != nil || geometry.background.is_some_and(|color| color[3] > 0.001) || geometry.bitmap || geometry.image ||
            ["Label", "AttributedStringView", "UnavailableView", "Button", "TableView", "CollectionView", "ImageView"]
                .iter().any(|suffix| name.ends_with(suffix))
        {
            let priority=if !children.is_empty()||geometry.mask!=nil{0}
                else if name.ends_with("Label")||name.ends_with("AttributedStringView")||geometry.bitmap{1}else{2};
            let rect=|r:CGRect|[r.origin.x,r.origin.y,r.size.width,r.size.height];
            rows.push((priority,visited,format!(
                "layer={layer:?} parent={parent:?} delegate={delegate:?} class={name} children={} hidden={hidden} alpha={alpha:.3} frame={:?} bounds={:?} bitmap={} image={} dirty={} mask={:?}",
                children.len(),rect(geometry.frame),rect(geometry.bounds),geometry.bitmap,geometry.image,geometry.dirty,geometry.mask)));
        }
    }
    // Preserve containers and text before repeated decorative image children.
    // The old 64-row traversal could omit the whole title/container hierarchy.
    rows.sort_by_key(|row|(row.0,row.1));
    rows.truncate(96);
    let rows=rows.into_iter().map(|row|row.2).collect::<Vec<_>>();
    let signature = rows.join("\n");
    let state = &mut env.framework_state.uikit.ui_view.summary;
    if signature == state.geometry_previous { return; }
    state.geometry_previous = signature;
    let remaining = state.geometry_remaining.get_or_insert(16);
    *remaining -= 1;
    log!("[UI-GEOMETRY] snapshot={} rows={} visited={}", 16 - *remaining, rows.len(), visited);
    for row in rows { log!("[UI-GEOMETRY] {}", row); }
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
