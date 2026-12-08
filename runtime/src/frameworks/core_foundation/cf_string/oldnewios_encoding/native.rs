/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Scalar/string-value bridge to the current Apple CoreFoundation encoding tables.
use std::ffi::{c_char, c_void};
type StringRef = *const c_void;
#[link(name = "CoreFoundation", kind = "framework")]
extern "C" {
    fn CFStringGetMaximumSizeForEncoding(length: isize, encoding: u32) -> isize;
    fn CFStringConvertEncodingToWindowsCodepage(encoding: u32) -> u32;
    fn CFStringConvertWindowsCodepageToEncoding(codepage: u32) -> u32;
    fn CFStringConvertEncodingToIANACharSetName(encoding: u32) -> StringRef;
    fn CFStringConvertIANACharSetNameToEncoding(name: StringRef) -> u32;
    fn CFStringCreateWithBytes(allocator: *const c_void, bytes: *const u8, length: isize,
                             encoding: u32, external: u8) -> StringRef;
    fn CFStringGetLength(string: StringRef) -> isize;
    fn CFStringGetCString(string: StringRef, buffer: *mut c_char, size: isize, encoding: u32) -> u8;
    fn CFRelease(object: *const c_void);
}
const UTF8: u32 = 0x0800_0100;

pub fn maximum_size(length: i32, encoding: u32) -> i32 {
    if length < 0 { return -1; }
    // Host CFIndex is 64-bit; a guest cannot allocate a larger signed CFIndex.
    i32::try_from(unsafe { CFStringGetMaximumSizeForEncoding(length as isize, encoding) })
        .unwrap_or(-1)
}
pub fn windows_codepage(encoding: u32) -> u32 {
    unsafe { CFStringConvertEncodingToWindowsCodepage(encoding) }
}
pub fn from_windows_codepage(codepage: u32) -> u32 {
    unsafe { CFStringConvertWindowsCodepageToEncoding(codepage) }
}
pub fn iana_name(encoding: u32) -> Option<String> {
    unsafe {
        // Borrowed system string: the caller must not release this value.
        let name = CFStringConvertEncodingToIANACharSetName(encoding);
        if name.is_null() { return None; }
        let size = CFStringGetLength(name).checked_mul(4)?.checked_add(1)?;
        let mut bytes = vec![0; usize::try_from(size).ok()?];
        if CFStringGetCString(name, bytes.as_mut_ptr().cast(), size, UTF8) == 0 { return None; }
        bytes.truncate(bytes.iter().position(|&byte| byte == 0)?);
        String::from_utf8(bytes).ok()
    }
}
pub fn from_iana_name(name: &str) -> u32 {
    unsafe {
        let value = CFStringCreateWithBytes(std::ptr::null(), name.as_ptr(), name.len() as isize, UTF8, 0);
        if value.is_null() { return u32::MAX; }
        let result = CFStringConvertIANACharSetNameToEncoding(value);
        CFRelease(value);
        result
    }
}
