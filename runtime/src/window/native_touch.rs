/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Actual native touch metadata travels with its corresponding queued event.
use super::{Event, FingerId};
use std::collections::HashMap;

#[repr(C)]
#[derive(Clone, Copy, Default, Debug)]
pub(crate) struct Sample {
    pub uptime: f64,
    pub radius: f32,
    pub radius_tolerance: f32,
    pub taps: u32,
    pub kind: u32,
}
// Must match the C transport record in legacy_touch_capture.inc, independently
// of the guest's ARM32 layouts. Both sides are compiled by the device build.
const _: [(); 24] = [(); std::mem::size_of::<Sample>()];
const _: [(); 16] = [(); std::mem::offset_of!(Sample, taps)];
pub(crate) type Samples = HashMap<FingerId, Sample>;

pub(crate) fn take(samples: &mut Samples, finger: i64, phase: u32, x: f32, y: f32, radius_scale: f32) {
    #[cfg(target_os = "ios")]
    unsafe {
        extern "C" {
            fn SDL_iOSLegacyTouchSampleTake(finger: i64, phase: u32, x: f32, y: f32, out: *mut Sample) -> i32;
        }
        let mut sample = Sample::default();
        if SDL_iOSLegacyTouchSampleTake(finger, phase, x, y, &mut sample) != 0 {
            sample.radius *= radius_scale;
            sample.radius_tolerance *= radius_scale;
            samples.insert(FingerId::Touch(finger), sample);
        }
    }
    #[cfg(not(target_os = "ios"))]
    let _ = (samples, finger, phase, x, y, radius_scale);
}

pub(crate) fn enable(enabled: bool) -> Option<f64> {
    #[cfg(target_os = "ios")]
    unsafe {
        extern "C" { fn SDL_iOSLegacyTouchCaptureEnable(enabled: i32) -> f64; }
        Some(SDL_iOSLegacyTouchCaptureEnable(enabled.into()))
    }
    #[cfg(not(target_os = "ios"))]
    { let _ = enabled; None }
}

pub(crate) type Queued = (Event, Samples);
