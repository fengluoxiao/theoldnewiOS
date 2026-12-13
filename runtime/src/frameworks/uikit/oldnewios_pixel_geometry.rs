/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! UIKit's scalar and point pixel alignment, not guest-PC substitutions.
use crate::{
    dyld::{export_c_func, FunctionExports},
    frameworks::core_graphics::{CGFloat, CGPoint, CGRect},
    objc::{id, msg, msg_class, nil},
    Environment,
};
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
    export_c_func!(UIRectCenteredIntegralRectScale(_, _, _)),
    export_c_func!(UIRectCenteredXInRectScale(_, _, _)),
    export_c_func!(UIRectCenteredYInRectScale(_, _, _)),
    export_c_func!(UIRoundToViewScale(_, _)),
    export_c_func!(UIFloorToViewScale(_, _)),
    export_c_func!(UICeilToViewScale(_, _)),
    export_c_func!(UIRoundToScreenScale(_, _)),
    export_c_func!(UIPointRoundToViewScale(_, _)),
];
