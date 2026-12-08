/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use crate::frameworks::core_audio_types::AudioStreamBasicDescription;
#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_capture_create(rate: f64, flags: u32, frame_bytes: u32, channels: u32, bits: u32, out: *mut usize) -> i32;
    fn oldnewios_capture_start(handle: usize) -> i32;
    fn oldnewios_capture_available(handle: usize) -> u32;
    fn oldnewios_capture_read(handle: usize, out: *mut u8, capacity: u32) -> u32;
    fn oldnewios_capture_pause(handle: usize);
    fn oldnewios_capture_error(handle: usize) -> i32;
    fn oldnewios_capture_close(handle: usize);
}
pub(super) struct Capture(usize);
impl Capture {
    pub(super) fn new(format: &AudioStreamBasicDescription) -> Result<Self, i32> {
        // This bridge transports PCM frames. Compressed packets need their
        // own packet descriptions and must never be presented as PCM bytes.
        if format.format_id != crate::frameworks::core_audio_types::kAudioFormatLinearPCM
            || format.frames_per_packet != 1 {
            return Err(0x666d743f); // kAudioFormatUnsupportedDataFormatError
        }
        #[cfg(target_os = "ios")]
        unsafe {
            let mut handle = 0;
            let status = oldnewios_capture_create(format.sample_rate, format.format_flags, format.bytes_per_frame,
                format.channels_per_frame, format.bits_per_channel, &mut handle);
            if status != 0 { return Err(status); }
            if handle == 0 { return Err(-50); }
            Ok(Self(handle))
        }
        #[cfg(not(target_os = "ios"))]
        { let _ = format; Err(-4) }
    }
    pub(super) fn start(&self) -> i32 {
        #[cfg(target_os = "ios")]
        unsafe { return oldnewios_capture_start(self.0); }
        #[cfg(not(target_os = "ios"))]
        -4
    }
    pub(super) fn available(&self) -> u32 {
        #[cfg(target_os = "ios")]
        unsafe { return oldnewios_capture_available(self.0); }
        #[cfg(not(target_os = "ios"))]
        0
    }
    pub(super) fn read(&self, out: &mut [u8]) -> usize {
        #[cfg(target_os = "ios")]
        unsafe { return oldnewios_capture_read(self.0, out.as_mut_ptr(), out.len().min(u32::MAX as usize) as u32) as usize; }
        #[cfg(not(target_os = "ios"))]
        { let _ = out; 0 }
    }
    pub(super) fn pause(&self) {
        #[cfg(target_os = "ios")]
        unsafe { oldnewios_capture_pause(self.0); }
    }
    pub(super) fn error(&self) -> i32 {
        #[cfg(target_os = "ios")]
        unsafe { return oldnewios_capture_error(self.0); }
        #[cfg(not(target_os = "ios"))]
        -4
    }
}
impl Drop for Capture {
    fn drop(&mut self) {
        #[cfg(target_os = "ios")]
        unsafe { oldnewios_capture_close(self.0); }
    }
}
