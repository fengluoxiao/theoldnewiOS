/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Display/clock API transport. Screen values describe the host drawable's
//! existing guest coordinate space; no old display server is started.
use crate::{dyld::{export_c_func, HostDylib, FunctionExports},
    frameworks::core_graphics::{CGSize, cg_affine_transform::CGAffineTransform}, mem::MutPtr, window::DeviceOrientation, Environment};
use std::f32::consts::{PI, FRAC_PI_2};
mod event_loop;

#[derive(Clone, Copy)]
struct Display { pixels: CGSize, scale: f32, rotation: f32 }
#[derive(Default)]
pub(super) struct State { display: Option<Display>, events: event_loop::State }

fn display(env: &mut Environment) -> Display {
    if let Some(display) = env.framework_state.graphics_services.display { return display; }
    let window = env.window();
    let (width, height) = window.screen_size(); let scale = window.screen_scale();
    let rotation = match window.current_rotation() {
        DeviceOrientation::Portrait => 0.0,
        DeviceOrientation::PortraitUpsideDown => PI,
        DeviceOrientation::LandscapeLeft => FRAC_PI_2,
        DeviceOrientation::LandscapeRight => -FRAC_PI_2,
    };
    // Until the original caller explicitly configures GS, query the current
    // host surface on every call. Caching the initial orientation here would
    // leave subsequent display queries stale after a host rotation.
    Display { pixels: CGSize { width: width as f32 * scale, height: height as f32 * scale }, scale, rotation }
}

fn GSInitialize(env: &mut Environment) { let _ = display(env); }
fn GSMainScreenSize(env: &mut Environment) -> CGSize { display(env).pixels }
fn GSMainScreenPixelSize(env: &mut Environment) -> CGSize { display(env).pixels }
fn GSMainScreenPointSize(env: &mut Environment) -> CGSize {
    let d = display(env); CGSize { width: d.pixels.width / d.scale, height: d.pixels.height / d.scale }
}
fn GSMainScreenScaleFactor(env: &mut Environment) -> f32 { display(env).scale }
// Verified in the iOS 9.3.2 implementation: this is a CGFloat in radians,
// returned in r0. The historical 2009 public reverse-engineered header's int
// declaration is not the ABI of this original UIKit dependency.
fn GSMainScreenOrientation(env: &mut Environment) -> f32 { display(env).rotation }
fn GSMainScreenWindowTransform(env: &mut Environment) -> CGAffineTransform {
    CGAffineTransform::make_rotation(-display(env).rotation)
}
fn GSMainScreenPositionTransform(env: &mut Environment) -> CGAffineTransform {
    let d = display(env);
    let rotation = CGAffineTransform::make_rotation(-d.rotation);
    let width = (d.pixels.width / d.scale) as f64;
    let height = (d.pixels.height / d.scale) as f64;
    // The original GS routine computes the rotated far corner with double
    // intermediates, clamps negative extents using fmaxf, then concatenates
    // a Core Graphics translation. These are display coordinates, not UI
    // layout or replacement view positions.
    let x = (-(width * rotation.a as f64 + height * rotation.c as f64) as f32).max(0.0);
    let y = (-(width * rotation.b as f64 + height * rotation.d as f64) as f32).max(0.0);
    rotation.concat(CGAffineTransform::make_translation(x, y))
}
fn GSSetMainScreenInfo(env: &mut Environment, pixels: CGSize, scale: f32, rotation: f32) {
    if ![pixels.width, pixels.height, scale, rotation].iter().all(|v| v.is_finite())
        || pixels.width <= 0.0 || pixels.height <= 0.0 || scale <= 0.0 {
        log!("[ORIGINAL-UI] rejected invalid GS display configuration {:?} scale={} rotation={}", pixels, scale, rotation);
        return;
    }
    env.framework_state.graphics_services.display = Some(Display { pixels, scale, rotation });
}
fn GSCurrentEventTimestamp(env: &mut Environment) -> u64 {
    env.startup_time.elapsed().as_nanos().try_into().unwrap()
}
fn _GSEventConvertFromMachTime(_env: &mut Environment, timestamp: u64) -> f64 {
    // Matches the runtime's mach_timebase_info (1/1, nanoseconds).
    timestamp as f64 / 1_000_000_000.0
}
fn BKSDisplayServicesStart(env: &mut Environment) {
    let d = display(env);
    log!("[ORIGINAL-UI] display service uses host surface pixels={:?} scale={} rotation={}", d.pixels, d.scale, d.rotation);
}
fn BKSDisplayServicesGetMainScreenInfo(env: &mut Environment,
    width: MutPtr<f32>, height: MutPtr<f32>, scale: MutPtr<f32>, rotation: MutPtr<f32>) {
    let d = display(env);
    for (pointer, value) in [(width, d.pixels.width), (height, d.pixels.height), (scale, d.scale), (rotation, d.rotation)] {
        if !pointer.is_null() { env.mem.write(pointer, value); }
    }
}
const FUNCTIONS: FunctionExports = &[
    export_c_func!(GSInitialize()), export_c_func!(GSMainScreenSize()),
    export_c_func!(GSMainScreenPixelSize()), export_c_func!(GSMainScreenPointSize()),
    export_c_func!(GSMainScreenScaleFactor()), export_c_func!(GSMainScreenOrientation()),
    export_c_func!(GSMainScreenWindowTransform()), export_c_func!(GSMainScreenPositionTransform()),
    export_c_func!(GSSetMainScreenInfo(_, _, _)), export_c_func!(GSCurrentEventTimestamp()),
    export_c_func!(_GSEventConvertFromMachTime(_)),
];
const BACKBOARD_FUNCTIONS: FunctionExports = &[
    export_c_func!(BKSDisplayServicesStart()), export_c_func!(BKSDisplayServicesGetMainScreenInfo(_, _, _, _)),
];
pub const DYLIB: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/GraphicsServices.framework/GraphicsServices", aliases: &[],
    class_exports: &[], constant_exports: &[], function_exports: &[FUNCTIONS, event_loop::FUNCTIONS],
};
pub const BACKBOARD: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/BackBoardServices.framework/BackBoardServices", aliases: &[],
    class_exports: &[], constant_exports: &[], function_exports: &[BACKBOARD_FUNCTIONS],
};
