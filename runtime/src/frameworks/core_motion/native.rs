/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
#[derive(Clone, Copy)]
pub(crate) struct Sample {
    pub flags: u32,
    pub values: [f64; 34],
}
#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_motion_request(owner: u64, mask: u32, interval: f64);
    fn oldnewios_motion_snapshot(out: *mut f64, count: u32) -> u32;
    fn oldnewios_motion_reset();
}
pub(crate) fn request(owner: u64, mask: u32, interval: f64) {
    #[cfg(target_os = "ios")]
    unsafe { oldnewios_motion_request(owner, mask, interval); }
    #[cfg(not(target_os = "ios"))]
    let _ = (owner, mask, interval);
}
pub(crate) fn snapshot() -> Sample {
    let mut sample = Sample { flags: 0, values: [0.0; 34] };
    #[cfg(target_os = "ios")]
    unsafe { sample.flags = oldnewios_motion_snapshot(sample.values.as_mut_ptr(), 34); }
    sample
}
pub(crate) fn reset() {
    #[cfg(target_os = "ios")]
    unsafe { oldnewios_motion_reset(); }
}
