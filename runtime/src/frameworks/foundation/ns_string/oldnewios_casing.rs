/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Locale-sensitive casing uses the host's public CoreFoundation Unicode data.
use super::*;
pub(super) fn transform(env: &mut Environment, text: id, locale: id, mode: u8) -> id {
    let input = to_rust_string(env, text).into_owned();
    let locale = if locale == nil {
        None
    } else {
        let value: id = msg![env;locale localeIdentifier];
        if value == nil {
            None
        } else {
            Some(to_rust_string(env, value).into_owned())
        }
    };
    #[cfg(target_vendor = "apple")]
    let converted = native::transform(&input, locale.as_deref(), mode);
    #[cfg(not(target_vendor = "apple"))]
    let converted: Option<String> = None;
    let output = converted.unwrap_or_else(|| {
        if mode == 1 {
            input.to_lowercase()
        } else if mode == 0 {
            input.to_uppercase()
        } else {
            input
        }
    });
    let result = from_rust_string(env, output);
    autorelease(env, result)
}
#[cfg(target_vendor = "apple")]
mod native {
    use std::ffi::{c_char, c_void};
    type Ref = *const c_void;
    #[link(name = "CoreFoundation", kind = "framework")]
    extern "C" {
        fn CFStringCreateWithBytes(a: Ref, b: *const u8, n: isize, e: u32, x: u8) -> Ref;
        fn CFStringCreateMutableCopy(a: Ref, n: isize, s: Ref) -> Ref;
        fn CFStringUppercase(s: Ref, l: Ref);
        fn CFStringLowercase(s: Ref, l: Ref);
        fn CFStringCapitalize(s: Ref, l: Ref);
        fn CFLocaleCreate(a: Ref, s: Ref) -> Ref;
        fn CFStringGetLength(s: Ref) -> isize;
        fn CFStringGetCString(s: Ref, b: *mut c_char, n: isize, e: u32) -> u8;
        fn CFRelease(s: Ref);
    }
    struct Owned(Ref);
    impl Drop for Owned {
        fn drop(&mut self) {
            if !self.0.is_null() {
                unsafe { CFRelease(self.0) }
            }
        }
    }
    unsafe fn string(s: &str) -> Owned {
        Owned(CFStringCreateWithBytes(
            std::ptr::null(),
            s.as_ptr(),
            s.len() as isize,
            0x08000100,
            0,
        ))
    }
    pub(super) fn transform(input: &str, locale: Option<&str>, mode: u8) -> Option<String> {
        unsafe {
            let input = string(input);
            if input.0.is_null() {
                return None;
            }
            let output = Owned(CFStringCreateMutableCopy(std::ptr::null(), 0, input.0));
            if output.0.is_null() {
                return None;
            }
            let locale = locale.map(|name| {
                let name = string(name);
                Owned(CFLocaleCreate(std::ptr::null(), name.0))
            });
            let locale = locale.as_ref().map_or(std::ptr::null(), |l| l.0);
            match mode {
                0 => CFStringUppercase(output.0, locale),
                1 => CFStringLowercase(output.0, locale),
                _ => CFStringCapitalize(output.0, locale),
            }
            let size = CFStringGetLength(output.0).checked_mul(4)?.checked_add(1)?;
            let mut bytes = vec![0; usize::try_from(size).ok()?];
            if CFStringGetCString(output.0, bytes.as_mut_ptr().cast(), size, 0x08000100) == 0 {
                return None;
            }
            bytes.truncate(bytes.iter().position(|&c| c == 0)?);
            String::from_utf8(bytes).ok()
        }
    }
}
