/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Shared XML document controls. Guest UIKit owns rendering, focus and touch.
use super::*;
use crate::frameworks::core_graphics::{CGPoint, CGRect, CGSize};
use plist::{Dictionary, Value};
use std::collections::HashMap;

#[derive(Default)]
pub(super) struct State {
    pub(super) root_controller: id,
    window: id,
    content: id,
    revision: u64,
    size: (f32, f32),
    pub(super) loaded: bool,
    meaningful: usize,
    drawn: Vec<id>,
    widgets: HashMap<u32, (id, bool)>,
    pub(super) resources: HashMap<String, String>,
}
fn rect(x: f32, y: f32, width: f32, height: f32) -> CGRect {
    CGRect {
        origin: CGPoint { x, y },
        size: CGSize { width, height },
    }
}
fn string<'a>(record: &'a Dictionary, key: &str) -> &'a str {
    record.get(key).and_then(Value::as_string).unwrap_or("")
}
fn children(record: &Dictionary) -> &[Value] {
    record
        .get("children")
        .and_then(Value::as_array)
        .map(Vec::as_slice)
        .unwrap_or(&[])
}
fn unsigned(record: &Dictionary, key: &str) -> Option<u64> {
    let value = record.get(key)?;
    value.as_unsigned_integer().or_else(|| {
        // JavaScriptCore's Foundation bridge can encode integral JS Numbers as
        // plist reals. Preserve stable node IDs/types/revisions across that ABI.
        let number = value.as_real()?;
        (number.is_finite()
            && number >= 0.0
            && number.fract() == 0.0
            && number <= 9_007_199_254_740_991.0)
            .then_some(number as u64)
    })
}
fn text(record: &Dictionary) -> String {
    if unsigned(record, "type") == Some(3) || unsigned(record, "type") == Some(4) {
        return string(record, "text").to_owned();
    }
    if matches!(
        string(record, "tag").to_ascii_lowercase().as_str(),
        "style" | "script"
    ) {
        return String::new();
    }
    children(record)
        .iter()
        .filter_map(Value::as_dictionary)
        .map(text)
        .collect()
}
fn add(env: &mut Environment, owner: id, view: id) {
    let content = env.objc.borrow::<Controller>(owner).view.content;
    () = msg![env;content addSubview:view];
    env.objc
        .borrow_mut::<Controller>(owner)
        .view
        .drawn
        .push(view);
    release(env, view);
}
fn attribute<'a>(record: &'a Dictionary, key: &str) -> &'a str {
    record
        .get("attributes")
        .and_then(Value::as_dictionary)
        .map(|a| string(a, key))
        .unwrap_or("")
}
fn dimension(s: &str, reference: f32) -> Option<f32> {
    let s = s.trim();
    let value = if let Some(s) = s.strip_suffix('%') {
        s.parse::<f32>().ok()? * reference / 100.0
    } else {
        s.trim_end_matches("px").parse::<f32>().ok()?
    };
    value.is_finite().then_some(value.max(0.0).min(8192.0))
}
fn style(record: &Dictionary, key: &str) -> Option<String> {
    if let Some(v) = record
        .get("style")
        .and_then(Value::as_dictionary)
        .and_then(|s| s.get(key))
        .and_then(Value::as_string)
    {
        return Some(v.to_owned());
    }
    attribute(record, "style")
        .split(';')
        .filter_map(|s| s.split_once(':'))
        .find(|(k, _)| k.trim() == key)
        .map(|(_, v)| v.trim().to_owned())
}
fn visible(record: &Dictionary) -> bool {
    !matches!(attribute(record, "hidden"), "true" | "1" | "yes")
        && style(record, "display").as_deref() != Some("none")
}
fn color(env: &mut Environment, text: &str) -> id {
    let text = text.trim().to_ascii_lowercase();
    let rgba = if let Some(hex) = text.strip_prefix('#') {
        let expanded = if hex.len() == 3 || hex.len() == 4 {
            hex.chars().flat_map(|c| [c, c]).collect::<String>()
        } else {
            hex.to_owned()
        };
        if expanded.len() != 6 && expanded.len() != 8 {
            return nil;
        }
        let Ok(value) = u32::from_str_radix(&expanded, 16) else {
            return nil;
        };
        if expanded.len() == 6 {
            [
                (value >> 16) as f32 / 255.0,
                ((value >> 8) & 255) as f32 / 255.0,
                (value & 255) as f32 / 255.0,
                1.0,
            ]
        } else {
            [
                (value >> 24) as f32 / 255.0,
                ((value >> 16) & 255) as f32 / 255.0,
                ((value >> 8) & 255) as f32 / 255.0,
                (value & 255) as f32 / 255.0,
            ]
        }
    } else if let Some(components) = text
        .strip_prefix("rgba(")
        .or_else(|| text.strip_prefix("rgb("))
    {
        let values = components
            .trim_end_matches(')')
            .split(',')
            .map(str::trim)
            .collect::<Vec<_>>();
        if values.len() != 3 && values.len() != 4 {
            return nil;
        }
        let mut rgba = [0.0, 0.0, 0.0, 1.0];
        for (index, part) in values.iter().enumerate() {
            let Ok(value) = part.trim_end_matches('%').parse::<f32>() else {
                return nil;
            };
            rgba[index] = if part.ends_with('%') {
                value / 100.0
            } else if index < 3 {
                value / 255.0
            } else {
                value
            };
        }
        rgba
    } else {
        match text.as_str() {
            "black" => [0.0, 0.0, 0.0, 1.0],
            "white" => [1.0, 1.0, 1.0, 1.0],
            "red" => [1.0, 0.0, 0.0, 1.0],
            "blue" => [0.0, 0.0, 1.0, 1.0],
            "gray" | "grey" => [0.5, 0.5, 0.5, 1.0],
            "transparent" => [0.0, 0.0, 0.0, 0.0],
            _ => return nil,
        }
    };
    let [red, green, blue, alpha] = rgba.map(|v| {
        if v.is_finite() {
            v.clamp(0.0, 1.0)
        } else {
            0.0
        }
    });
    msg_class![env;UIColor colorWithRed:red green:green blue:blue alpha:alpha]
}
fn spacing(node: &Dictionary, key: &str, width: f32) -> [f32; 4] {
    let text = style(node, key).unwrap_or_default();
    let values = text
        .split_whitespace()
        .filter_map(|s| dimension(s, width))
        .collect::<Vec<_>>();
    let mut result = match values.as_slice() {
        [one] => [*one; 4],
        [vertical, horizontal] => [*vertical, *horizontal, *vertical, *horizontal],
        [top, horizontal, bottom] => [*top, *horizontal, *bottom, *horizontal],
        [top, right, bottom, left] => [*top, *right, *bottom, *left],
        _ => [0.0; 4],
    };
    for (index, side) in ["top", "right", "bottom", "left"].iter().enumerate() {
        if let Some(value) = style(node, &format!("{key}-{side}"))
            .as_deref()
            .and_then(|v| dimension(v, width))
        {
            result[index] = value;
        }
    }
    result
}
fn layout(
    env: &mut Environment,
    owner: id,
    node: &Dictionary,
    x: f32,
    y: f32,
    width: f32,
    seen: &mut Vec<u32>,
) -> f32 {
    if !visible(node) {
        return 0.0;
    }
    let margin = spacing(node, "margin", width);
    let padding = spacing(node, "padding", width);
    let width = style(node, "width")
        .as_deref()
        .and_then(|s| dimension(s, width))
        .or_else(|| dimension(attribute(node, "width"), width))
        .unwrap_or(width)
        .min(width)
        .max(1.0);
    let inner = (width - margin[1] - margin[3] - padding[1] - padding[3]).max(1.0);
    let backdrop = style(node, "background-color")
        .map(|text| color(env, &text))
        .filter(|&v| v != nil)
        .map(|color| {
            let view: id = msg_class![env;UIView new];
            () = msg![env;view setBackgroundColor:color];
            add(env, owner, view);
            view
        });
    let height = content_layout(
        env,
        owner,
        node,
        x + margin[3] + padding[3],
        y + margin[0] + padding[0],
        inner,
        seen,
    );
    let height = style(node, "height")
        .as_deref()
        .and_then(|s| dimension(s, width))
        .unwrap_or(height)
        + padding[0]
        + padding[2];
    if let Some(view) = backdrop {
        let frame = rect(
            x + margin[3],
            y + margin[0],
            width - margin[1] - margin[3],
            height,
        );
        () = msg![env;view setFrame:frame];
    }
    height + margin[0] + margin[2]
}
fn widget(env: &mut Environment, owner: id, node: u32, field: bool) -> id {
    if let Some(&(view, was_field)) = env.objc.borrow::<Controller>(owner).view.widgets.get(&node) {
        if field == was_field {
            return view;
        }
    }
    if let Some((old, was_field)) = env
        .objc
        .borrow_mut::<Controller>(owner)
        .view
        .widgets
        .remove(&node)
    {
        if was_field {
            () = msg![env;old setDelegate:nil];
        }
        () = msg![env;old removeFromSuperview];
        release(env, old);
    }
    let view: id = if field {
        msg_class![env;UITextField new]
    } else {
        let v: id = msg_class![env;UIButton buttonWithType:1i32];
        retain(env, v)
    };
    let tag = node as i32;
    () = msg![env;view setTag:tag];
    let (action, events) = if field {
        ("documentEditing:", 1u32 << 17)
    } else {
        ("documentControl:", 1u32 << 6)
    };
    let selector = env.objc.register_host_selector(action.into(), &mut env.mem);
    () = msg![env;view addTarget:owner action:selector forControlEvents:events];
    if field {
        () = msg![env;view setDelegate:owner];
        () = msg![env;view setBorderStyle:3i32];
    }
    let content = env.objc.borrow::<Controller>(owner).view.content;
    () = msg![env;content addSubview:view];
    env.objc
        .borrow_mut::<Controller>(owner)
        .view
        .widgets
        .insert(node, (view, field));
    view
}
fn image_path(env: &Environment, owner: id, source: &str) -> Option<String> {
    if let Some(path) = source.strip_prefix("file://") {
        return Some(path.to_owned());
    }
    if source.starts_with('/') {
        return Some(source.to_owned());
    }
    let name = source.strip_prefix("resource://").unwrap_or(source);
    let resources = &env.objc.borrow::<Controller>(owner).view.resources;
    if let Some(path) = resources.get(name) {
        return Some(path.clone());
    }
    for extension in ["png", "jpg", "jpeg"] {
        for scale in ["@2x", "", "@3x"] {
            let candidate = format!("{name}{scale}.{extension}");
            if let Some(path) = resources.get(&candidate) {
                return Some(path.clone());
            }
        }
    }
    if let Some((stem, extension)) = name.rsplit_once('.') {
        for scale in ["@2x", "@3x"] {
            if let Some(path) = resources.get(&format!("{stem}{scale}.{extension}")) {
                return Some(path.clone());
            }
        }
    }
    None
}
fn content_layout(
    env: &mut Environment,
    owner: id,
    node: &Dictionary,
    x: f32,
    y: f32,
    width: f32,
    seen: &mut Vec<u32>,
) -> f32 {
    if !visible(node) {
        return 0.0;
    }
    let kind = unsigned(node, "type").unwrap_or(1);
    let tag = string(node, "tag").to_ascii_lowercase();
    if matches!(
        tag.as_str(),
        "style" | "script" | "entityproviderlist" | "entityprovider" | "meta" | "link"
    ) {
        return 0.0;
    }
    let node_id = unsigned(node, "id").unwrap_or(0) as u32;
    if matches!(tag.as_str(), "button" | "textfield" | "input" | "textarea") {
        let field = tag != "button";
        let control = widget(env, owner, node_id, field);
        env.objc.borrow_mut::<Controller>(owner).view.meaningful += 1;
        let parent = env.objc.borrow::<Controller>(owner).view.content;
        () = msg![env;parent bringSubviewToFront:control];
        seen.push(node_id);
        let height = dimension(attribute(node, "height"), width)
            .unwrap_or(if field { 40.0 } else { 44.0 })
            .max(24.0);
        let frame = rect(x, y, width, height);
        () = msg![env;control setFrame:frame];
        if field {
            let value = attribute(node, "value");
            let desired = ns_string::from_rust_string(env, value.to_owned());
            let old: id = msg![env;control text];
            let equal: bool = msg![env;old isEqualToString:desired];
            if !equal {
                () = msg![env;control setText:desired];
            }
            release(env, desired);
            let placeholder =
                ns_string::from_rust_string(env, attribute(node, "placeholder").to_owned());
            () = msg![env;control setPlaceholder:placeholder];
            release(env, placeholder);
        } else {
            let title = ns_string::from_rust_string(env, text(node).trim().to_owned());
            () = msg![env;control setTitle:title forState:0u32];
            release(env, title);
            if let Some(text) = style(node, "color") {
                let color = color(env, &text);
                if color != nil {
                    () = msg![env;control setTitleColor:color forState:0u32];
                }
            }
        }
        let disabled = matches!(attribute(node, "disabled"), "true" | "1" | "yes");
        () = msg![env;control setEnabled:(!disabled)];
        return height + 6.0;
    }
    if matches!(tag.as_str(), "img" | "image") {
        let source = attribute(node, "src");
        if source.is_empty() {
            return 0.0;
        }
        let image: id = if let Some(identifier) = source.strip_prefix("media-artwork://") {
            let Ok(identifier) = identifier.parse::<u64>() else {
                return 0.0;
            };
            let height = dimension(attribute(node, "height"), width).unwrap_or(width);
            crate::frameworks::media_player::native_media::artwork_image(
                env,
                identifier,
                CGSize { width, height },
            )
        } else {
            let Some(path) = image_path(env, owner, source) else {
                log!("[DOCUMENT-VIEW] image resource unavailable: {}", source);
                return dimension(attribute(node, "height"), width).unwrap_or(0.0);
            };
            let path = ns_string::from_rust_string(env, path);
            let image: id = msg_class![env;UIImage imageWithContentsOfFile:path];
            release(env, path);
            image
        };
        if image == nil {
            return 0.0;
        }
        let size: CGSize = msg![env;image size];
        let height = dimension(attribute(node, "height"), width)
            .unwrap_or(if size.width > 0.0 {
                width * size.height / size.width
            } else {
                0.0
            })
            .min(1024.0);
        let view: id = msg_class![env;UIImageView new];
        () = msg![env;view setImage:image];
        () = msg![env;view setContentMode:1i32];
        let frame = rect(x, y, width, height);
        () = msg![env;view setFrame:frame];
        add(env, owner, view);
        env.objc.borrow_mut::<Controller>(owner).view.meaningful += 1;
        return height + 4.0;
    }
    if kind == 3
        || kind == 4
        || matches!(
            tag.as_str(),
            "title" | "subtitle" | "text" | "description" | "label" | "span" | "p"
        )
    {
        let content = text(node);
        let content = content.trim();
        if content.is_empty() {
            return 0.0;
        }
        let font_size = style(node, "font-size")
            .as_deref()
            .and_then(|s| dimension(s, width))
            .unwrap_or(match tag.as_str() {
                "title" => 24.0,
                "subtitle" => 18.0,
                _ => 16.0,
            })
            .clamp(8.0, 128.0);
        let label: id = msg_class![env;UILabel new];
        let string = ns_string::from_rust_string(env, content.to_owned());
        () = msg![env;label setText:string];
        release(env, string);
        () = msg![env;label setNumberOfLines:0i32];
        let bold = style(node, "font-weight")
            .map(|s| s == "bold" || s == "bolder" || s.parse::<u32>().is_ok_and(|v| v >= 600))
            .unwrap_or(false);
        let font: id = if bold {
            msg_class![env;UIFont boldSystemFontOfSize:font_size]
        } else {
            msg_class![env;UIFont systemFontOfSize:font_size]
        };
        () = msg![env;label setFont:font];
        if let Some(text) = style(node, "color") {
            let color = color(env, &text);
            if color != nil {
                () = msg![env;label setTextColor:color];
            }
        }
        let alignment = match style(node, "text-align").as_deref() {
            Some("center") => 1i32,
            Some("right") => 2i32,
            _ => 0i32,
        };
        () = msg![env;label setTextAlignment:alignment];
        let limit = CGSize {
            width,
            height: 4096.0,
        };
        let measured: CGSize = msg![env;label sizeThatFits:limit];
        let height = measured.height.max(font_size + 4.0).min(4096.0);
        let frame = rect(x, y, width, height);
        () = msg![env;label setFrame:frame];
        add(env, owner, label);
        env.objc.borrow_mut::<Controller>(owner).view.meaningful += 1;
        return height + 6.0;
    }
    if matches!(tag.as_str(), "divider" | "separator") {
        let view: id = msg_class![env;UIView new];
        let color: id = msg_class![env;UIColor lightGrayColor];
        () = msg![env;view setBackgroundColor:color];
        let frame = rect(x, y, width, 1.0);
        () = msg![env;view setFrame:frame];
        add(env, owner, view);
        return 9.0;
    }
    let children = children(node);
    let horizontal = matches!(tag.as_str(), "row" | "hstack" | "horizontalstack")
        || style(node, "flex-direction").as_deref() == Some("row");
    let mut height = 0.0f32;
    if horizontal && !children.is_empty() {
        let cell = width / children.len() as f32;
        for (i, node) in children.iter().filter_map(Value::as_dictionary).enumerate() {
            height = height.max(layout(
                env,
                owner,
                node,
                x + i as f32 * cell,
                y,
                (cell - 4.0).max(1.0),
                seen,
            ));
        }
    } else {
        for child in children.iter().filter_map(Value::as_dictionary) {
            height += layout(env, owner, child, x, y + height, width, seen);
        }
    }
    height
}
fn ensure_root(env: &mut Environment, owner: id) {
    if env.objc.borrow::<Controller>(owner).view.root_controller != nil {
        return;
    }
    let screen: id = msg_class![env;UIScreen mainScreen];
    let bounds: CGRect = msg![env;screen bounds];
    let root: id = msg_class![env;UIViewController new];
    let view: id = msg![env;root view];
    let white: id = msg_class![env;UIColor whiteColor];
    () = msg![env;view setBackgroundColor:white];
    let scroll: id = msg_class![env;UIScrollView alloc];
    let scroll: id = msg![env;scroll initWithFrame:bounds];
    () = msg![env;scroll setAutoresizingMask:18u32];
    () = msg![env;view addSubview:scroll];
    let window: id = msg_class![env;UIWindow alloc];
    let window: id = msg![env;window initWithFrame:bounds];
    () = msg![env;window setRootViewController:root];
    () = msg![env;window makeKeyAndVisible];
    let state = &mut env.objc.borrow_mut::<Controller>(owner).view;
    state.root_controller = root;
    state.window = window;
    state.content = scroll;
}
pub(super) fn update(env: &mut Environment, owner: id) {
    let screen: id = msg_class![env;UIScreen mainScreen];
    let bounds: CGRect = msg![env;screen bounds];
    let size = (bounds.size.width, bounds.size.height);
    let snapshot = {
        let script = env.objc.borrow::<Controller>(owner).script.clone();
        if let Some(script) = &script {
            script.viewport(env, size.0, size.1);
        }
        script.and_then(|script| script.document(env))
    };
    let Some(snapshot) = snapshot else {
        return;
    };
    let Some(snapshot) = snapshot.as_dictionary() else {
        return;
    };
    if let Some(error) = snapshot.get("error").and_then(Value::as_string) {
        fail(env, owner, error.to_owned());
        return;
    }
    let Some(document) = snapshot.get("document").and_then(Value::as_dictionary) else {
        return;
    };
    let revision = unsigned(snapshot, "revision").unwrap_or(0);
    let old = &env.objc.borrow::<Controller>(owner).view;
    if old.revision == revision && old.size == size {
        return;
    }
    ensure_root(env, owner);
    let drawn = std::mem::take(&mut env.objc.borrow_mut::<Controller>(owner).view.drawn);
    for view in drawn {
        () = msg![env;view removeFromSuperview];
    }
    let mut seen = Vec::new();
    env.objc.borrow_mut::<Controller>(owner).view.meaningful = 0;
    let height = layout(
        env,
        owner,
        document,
        12.0,
        12.0,
        (size.0 - 24.0).max(1.0),
        &mut seen,
    );
    let stale = env
        .objc
        .borrow::<Controller>(owner)
        .view
        .widgets
        .keys()
        .copied()
        .filter(|id| !seen.contains(id))
        .collect::<Vec<_>>();
    for id in stale {
        let (view, field) = env
            .objc
            .borrow_mut::<Controller>(owner)
            .view
            .widgets
            .remove(&id)
            .unwrap();
        if field {
            () = msg![env;view setDelegate:nil];
        }
        () = msg![env;view removeFromSuperview];
        release(env, view);
    }
    let content = env.objc.borrow::<Controller>(owner).view.content;
    let frame = rect(0.0, 0.0, size.0, size.1);
    () = msg![env;content setFrame:frame];
    let extent = CGSize {
        width: size.0,
        height: height + 24.0,
    };
    () = msg![env;content setContentSize:extent];
    let state = &mut env.objc.borrow_mut::<Controller>(owner).view;
    state.revision = revision;
    state.size = size;
    let first = !state.loaded && state.meaningful > 0;
    if first {
        state.loaded = true;
    }
    if first {
        log!("[DOCUMENT-VIEW] first actual XML controls installed into guest UIKit");
        let blocks = std::mem::take(&mut env.objc.borrow_mut::<Controller>(owner).blocks);
        for block in blocks {
            crate::libc::blocks::invoke(env, block.cast_mut().cast());
            crate::libc::blocks::release_block(env, block);
        }
    }
}
pub(super) fn begin_load(env: &mut Environment, owner: id) {
    env.framework_state
        .private_media
        .controllers
        .retain(|&id| id != owner);
    let old_script = env.objc.borrow_mut::<Controller>(owner).script.take();
    drop(old_script);
    close(env, owner);
}
pub(super) fn control(env: &mut Environment, owner: id, sender: id, event: &str, with_text: bool) {
    let node: i32 = msg![env;sender tag];
    let text = if with_text {
        let text: id = msg![env;sender text];
        Some(ns_string::to_rust_string(env, text).into_owned())
    } else {
        None
    };
    let script = env.objc.borrow::<Controller>(owner).script.clone();
    if let Some(script) = script {
        script.event(env, node as u32, event, text.as_deref());
    }
}
pub(super) fn close(env: &mut Environment, owner: id) {
    let state = std::mem::take(&mut env.objc.borrow_mut::<Controller>(owner).view);
    for (_, (widget, field)) in state.widgets {
        if field {
            () = msg![env;widget setDelegate:nil];
        }
        release(env, widget);
    }
    let window = state.window;
    if window != nil {
        () = msg![env;window setHidden:true];
        () = msg![env;window setRootViewController:nil];
    }
    release(env, window);
    release(env, state.content);
    release(env, state.root_controller);
}
