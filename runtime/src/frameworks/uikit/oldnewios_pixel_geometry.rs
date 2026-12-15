/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! UIKit's scalar and point pixel alignment, not guest-PC substitutions.
use crate::{
    dyld::{export_c_func, FunctionExports},
    frameworks::core_graphics::{CGFloat, CGPoint, CGRect},
    objc::{id, msg, msg_class, nil},
    Environment,
};
mod rect;
pub(crate) fn UIRectIntegralWithScale(_env: &mut Environment, value: CGRect, scale: CGFloat) -> CGRect {
    let [x,y,width,height]=rect::integral([value.origin.x,value.origin.y,value.size.width,value.size.height],scale);
    CGRect {origin:CGPoint{x,y},size:crate::frameworks::core_graphics::CGSize{width,height}}
}
fn program_sdk(env: &Environment) -> u32 {
    let Some(binary) = env.bins.first() else { return 0; };
    if binary.text_base == 0 { return 0; }
    let base = crate::mem::ConstPtr::<u32>::from_bits(binary.text_base);
    if env.mem.read(base) != 0xfeed_face { return 0; }
    let count: u32 = env.mem.read(base + 4);
    let bytes: u32 = env.mem.read(base + 5);
    let mut offset = 28u32;
    let Some(end) = offset.checked_add(bytes) else { return 0; };
    for _ in 0..count {
        if offset > end || end - offset < 8 { break; }
        let command = base.cast::<u8>() + offset;
        let kind: u32 = env.mem.read(command.cast());
        let size: u32 = env.mem.read((command + 4).cast());
        if size < 8 || size > end - offset { break; }
        if kind == 0x25 && size >= 16 { return env.mem.read((command + 12).cast()); }
        if kind == 0x32 && size >= 24 { return env.mem.read((command + 20).cast()); }
        offset += size;
    }
    0
}
// UIKit 9's reference implementation distinguishes pre-iOS7 linked clients,
// not the OS version of the modern host running the compatibility layer.
pub(crate) fn _UIApplicationUsesLegacyUI(env: &mut Environment) -> bool {
    let sdk = program_sdk(env);
    sdk != 0 && sdk < 0x0007_0000
}
pub(crate) fn UIInterfaceGetContentDisabledAlpha(env: &mut Environment) -> CGFloat {
    if !_UIApplicationUsesLegacyUI(env) { return 0.4; }
    let device: id = msg_class![env;UIDevice currentDevice];
    let idiom: i32 = msg![env;device userInterfaceIdiom];
    if idiom == 1 { 0.5 } else { 0.8 }
}
fn screen_scale(env: &mut Environment, screen: id) -> CGFloat {
    let screen = if screen == nil {
        msg_class![env;UIScreen mainScreen]
    } else {
        screen
    };
    let scale: CGFloat = msg![env;screen scale];
    if scale.is_finite() && scale > 0.0 {
        scale
    } else {
        1.0
    }
}
fn view_scale(env: &mut Environment, view: id) -> CGFloat {
    let scale: CGFloat = msg![env;view _currentScreenScale];
    if scale.is_finite() && scale > 0.0 {
        scale
    } else {
        screen_scale(env, nil)
    }
}
pub(crate) fn UIRoundToViewScale(env: &mut Environment, value: CGFloat, view: id) -> CGFloat {
    let scale = view_scale(env, view);
    (value * scale).round() / scale
}
pub(crate) fn UIFloorToViewScale(env: &mut Environment, value: CGFloat, view: id) -> CGFloat {
    let scale = view_scale(env, view);
    (value * scale).floor() / scale
}
pub(crate) fn UICeilToViewScale(env: &mut Environment, value: CGFloat, view: id) -> CGFloat {
    let scale = view_scale(env, view);
    (value * scale).ceil() / scale
}
pub(crate) fn UIRoundToScreenScale(env: &mut Environment, value: CGFloat, screen: id) -> CGFloat {
    let scale = screen_scale(env, screen);
    (value * scale).round() / scale
}
pub(crate) fn UIPointRoundToViewScale(env: &mut Environment, point: CGPoint, view: id) -> CGPoint {
    CGPoint {
        x: UIRoundToViewScale(env, point.x, view),
        y: UIRoundToViewScale(env, point.y, view),
    }
}
pub(crate) fn UIRectCenteredXInRectScale(
    env: &mut Environment,
    mut rect: CGRect,
    bounds: CGRect,
    scale: CGFloat,
) -> CGRect {
    let scale = if scale == 0.0 {
        screen_scale(env, nil)
    } else {
        scale
    };
    let x = (bounds.origin.x as f64 + (bounds.size.width - rect.size.width) as f64 * 0.5) as f32;
    rect.origin.x = (x * scale).round() / scale;
    rect
}
pub(crate) fn UIRectCenteredYInRectScale(
    env: &mut Environment,
    mut rect: CGRect,
    bounds: CGRect,
    scale: CGFloat,
) -> CGRect {
    let scale = if scale == 0.0 {
        screen_scale(env, nil)
    } else {
        scale
    };
    let y = (bounds.origin.y as f64 + (bounds.size.height - rect.size.height) as f64 * 0.5) as f32;
    rect.origin.y = (y * scale).round() / scale;
    rect
}
pub(crate) fn UIRectCenteredIntegralRectScale(
    env: &mut Environment,
    rect: CGRect,
    bounds: CGRect,
    scale: CGFloat,
) -> CGRect {
    let rect = UIRectCenteredXInRectScale(env, rect, bounds, scale);
    UIRectCenteredYInRectScale(env, rect, bounds, scale)
}
pub(crate) const FUNCTIONS: FunctionExports = &[
    export_c_func!(UIRectIntegralWithScale(_, _)),
    export_c_func!(_UIApplicationUsesLegacyUI()),
    export_c_func!(UIInterfaceGetContentDisabledAlpha()),
    export_c_func!(UIRectCenteredIntegralRectScale(_, _, _)),
    export_c_func!(UIRectCenteredXInRectScale(_, _, _)),
    export_c_func!(UIRectCenteredYInRectScale(_, _, _)),
    export_c_func!(UIRoundToViewScale(_, _)),
    export_c_func!(UIFloorToViewScale(_, _)),
    export_c_func!(UICeilToViewScale(_, _)),
    export_c_func!(UIRoundToScreenScale(_, _)),
    export_c_func!(UIPointRoundToViewScale(_, _)),
];
