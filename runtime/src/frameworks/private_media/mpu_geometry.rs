/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Shared MPUFoundation geometry contracts, verified against ARMv7 exports.
use crate::{
    dyld::FunctionExports,
    export_c_func,
    frameworks::core_graphics::{CGFloat, CGSize},
    objc::{id, msg, msg_class},
    Environment,
};

// The reference uses a strict absolute comparison with FLT_EPSILON, not a
// relative epsilon and not <=. Infinity minus itself and NaN compare false.
fn equal(a: CGFloat, b: CGFloat) -> bool {
    (b - a).abs() < f32::EPSILON
}
pub(crate) fn MPUFloatEqualToFloat(_: &mut Environment, a: CGFloat, b: CGFloat) -> bool {
    equal(a, b)
}
pub(crate) fn MPUFloatLessThanOrEqualToFloat(_: &mut Environment, a: CGFloat, b: CGFloat) -> bool {
    a < b || equal(a, b)
}
pub(crate) fn MPUFloatGreaterThanOrEqualToFloat(_: &mut Environment, a: CGFloat, b: CGFloat) -> bool {
    a > b || equal(a, b)
}
pub(crate) fn MPUSizeEqualToSize(_: &mut Environment, a: CGSize, b: CGSize) -> bool {
    equal(a.width, b.width) && equal(a.height, b.height)
}
pub(crate) fn MPUFloatGetSafeScaleForValue(env: &mut Environment, scale: CGFloat) -> CGFloat {
    if !equal(scale, 0.0) {
        return scale;
    }
    let screen: id = msg_class![env; UIScreen mainScreen];
    msg![env; screen scale]
}
pub(crate) fn MPUFloatFloorForScale(env: &mut Environment, value: CGFloat, scale: CGFloat) -> CGFloat {
    let scale = MPUFloatGetSafeScaleForValue(env, scale);
    (value * scale).floor() / scale
}
pub(crate) fn MPUFloatRoundForScale(env: &mut Environment, value: CGFloat, scale: CGFloat) -> CGFloat {
    let scale = MPUFloatGetSafeScaleForValue(env, scale);
    (value * scale).round() / scale
}
pub(crate) fn MPUFloatCeilForScale(env: &mut Environment, value: CGFloat, scale: CGFloat) -> CGFloat {
    let scale = MPUFloatGetSafeScaleForValue(env, scale);
    (value * scale).ceil() / scale
}
pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(MPUFloatEqualToFloat(_, _)),
    export_c_func!(MPUFloatLessThanOrEqualToFloat(_, _)),
    export_c_func!(MPUFloatGreaterThanOrEqualToFloat(_, _)),
    export_c_func!(MPUSizeEqualToSize(_, _)),
    export_c_func!(MPUFloatGetSafeScaleForValue(_)),
    export_c_func!(MPUFloatFloorForScale(_, _)),
    export_c_func!(MPUFloatRoundForScale(_, _)),
    export_c_func!(MPUFloatCeilForScale(_, _)),
];
