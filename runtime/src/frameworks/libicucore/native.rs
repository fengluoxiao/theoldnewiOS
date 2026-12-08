/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Call the platform ICU engine without changing regex syntax or UTF-16 offsets.
use libloading::Library;
use std::ffi::c_void;
use std::sync::LazyLock;

#[repr(C)]
#[derive(Default)]
pub struct ParseError {
    pub line: i32,
    pub offset: i32,
    pub pre: [u16; 16],
    pub post: [u16; 16],
}
type Open = unsafe extern "C" fn(*const u16, i32, u32, *mut ParseError, *mut i32) -> *mut c_void;
type Close = unsafe extern "C" fn(*mut c_void);
type Count = unsafe extern "C" fn(*mut c_void, *mut i32) -> i32;
type SetText = unsafe extern "C" fn(*mut c_void, *const u16, i32, *mut i32);
type Find = unsafe extern "C" fn(*mut c_void, i32, *mut i32) -> i8;
type Next = unsafe extern "C" fn(*mut c_void, *mut i32) -> i8;
type Boundary = unsafe extern "C" fn(*mut c_void, i32, *mut i32) -> i32;
type Reset = unsafe extern "C" fn(*mut c_void, i32, *mut i32);
type Append =
    unsafe extern "C" fn(*mut c_void, *const u16, i32, *mut *mut u16, *mut i32, *mut i32) -> i32;
type Tail = unsafe extern "C" fn(*mut c_void, *mut *mut u16, *mut i32, *mut i32) -> i32;

struct Api {
    _library: Library,
    open: Open,
    close: Close,
    count: Count,
    set_text: SetText,
    find: Find,
    next: Next,
    start: Boundary,
    end: Boundary,
    reset: Reset,
    append: Append,
    tail: Tail,
}
impl Api {
    fn load() -> Result<Self, String> {
        #[cfg(target_vendor = "apple")]
        let names = vec!["/usr/lib/libicucore.A.dylib".to_string()];
        #[cfg(target_os = "windows")]
        let names: Vec<_> = (60..=110).rev().map(|n| format!("icuin{n}.dll")).collect();
        #[cfg(not(any(target_vendor = "apple", target_os = "windows")))]
        let names: Vec<_> = std::iter::once("libicui18n.so".into())
            .chain((40..=110).rev().map(|n| format!("libicui18n.so.{n}")))
            .collect();
        for name in names {
            let Ok(library) = (unsafe { Library::new(&name) }) else {
                continue;
            };
            let suffix = std::iter::once(String::new())
                .chain((40..=110).rev().map(|n| format!("_{n}")))
                .find(|suffix| unsafe {
                    library
                        .get::<Open>(format!("uregex_open{suffix}\0").as_bytes())
                        .is_ok()
                });
            let Some(suffix) = suffix else {
                continue;
            };
            unsafe fn symbol<T: Copy>(
                lib: &Library,
                name: &str,
                suffix: &str,
            ) -> Result<T, String> {
                lib.get::<T>(format!("{name}{suffix}\0").as_bytes())
                    .map(|x| *x)
                    .map_err(|e| e.to_string())
            }
            // All symbols use the same detected ABI suffix and library lifetime.
            return unsafe {
                Ok(Self {
                    open: symbol(&library, "uregex_open", &suffix)?,
                    close: symbol(&library, "uregex_close", &suffix)?,
                    count: symbol(&library, "uregex_groupCount", &suffix)?,
                    set_text: symbol(&library, "uregex_setText", &suffix)?,
                    find: symbol(&library, "uregex_find", &suffix)?,
                    next: symbol(&library, "uregex_findNext", &suffix)?,
                    start: symbol(&library, "uregex_start", &suffix)?,
                    end: symbol(&library, "uregex_end", &suffix)?,
                    reset: symbol(&library, "uregex_reset", &suffix)?,
                    append: symbol(&library, "uregex_appendReplacement", &suffix)?,
                    tail: symbol(&library, "uregex_appendTail", &suffix)?,
                    _library: library,
                })
            };
        }
        Err("System ICU regular-expression library unavailable".into())
    }
}
static API: LazyLock<Result<Api, String>> = LazyLock::new(Api::load);

pub struct Regex {
    api: &'static Api,
    pointer: *mut c_void,
    // uregex_setText borrows this allocation until the next setText/close.
    text: Vec<u16>,
}
impl Drop for Regex {
    fn drop(&mut self) {
        unsafe { (self.api.close)(self.pointer) };
    }
}
impl Regex {
    pub fn open(
        pattern: &[u16],
        flags: u32,
        parse: &mut ParseError,
        status: &mut i32,
    ) -> Option<Self> {
        if *status > 0 {
            return None;
        }
        let api = match &*API {
            Ok(api) => api,
            Err(_) => {
                *status = 16;
                return None;
            } // U_UNSUPPORTED_ERROR
        };
        let pointer =
            unsafe { (api.open)(pattern.as_ptr(), pattern.len() as i32, flags, parse, status) };
        if pointer.is_null() {
            return None;
        }
        Some(Self {
            api,
            pointer,
            text: Vec::new(),
        })
    }
    pub fn set_text(&mut self, mut text: Vec<u16>, status: &mut i32) {
        if *status > 0 {
            return;
        }
        let length = text.len() as i32;
        // Keep a non-null valid address even for an empty document.
        text.push(0);
        unsafe {
            (self.api.set_text)(self.pointer, text.as_ptr(), length, status);
        }
        if *status <= 0 {
            self.text = text;
        }
    }
    pub fn count(&self, status: &mut i32) -> i32 {
        unsafe { (self.api.count)(self.pointer, status) }
    }
    pub fn find(&self, start: i32, status: &mut i32) -> bool {
        unsafe { (self.api.find)(self.pointer, start, status) != 0 }
    }
    pub fn next(&self, status: &mut i32) -> bool {
        unsafe { (self.api.next)(self.pointer, status) != 0 }
    }
    pub fn start(&self, group: i32, status: &mut i32) -> i32 {
        unsafe { (self.api.start)(self.pointer, group, status) }
    }
    pub fn end(&self, group: i32, status: &mut i32) -> i32 {
        unsafe { (self.api.end)(self.pointer, group, status) }
    }
    pub fn reset(&self, start: i32, status: &mut i32) {
        unsafe {
            (self.api.reset)(self.pointer, start, status);
        }
    }
    /// Return written units and ICU's required-length result. A private buffer
    /// prevents native pointers from ever referring into relocatable guest RAM.
    pub fn append(
        &self,
        replacement: Option<&[u16]>,
        capacity: i32,
        status: &mut i32,
    ) -> (Vec<u16>, i32, i32) {
        if capacity < 0 {
            *status = 1;
            return (Vec::new(), 0, capacity);
        }
        let mut output = vec![0u16; capacity.max(1) as usize];
        let mut cursor = output.as_mut_ptr();
        let mut remaining = capacity;
        let length = unsafe {
            match replacement {
                Some(value) => (self.api.append)(
                    self.pointer,
                    value.as_ptr(),
                    value.len() as i32,
                    &mut cursor,
                    &mut remaining,
                    status,
                ),
                None => (self.api.tail)(self.pointer, &mut cursor, &mut remaining, status),
            }
        };
        let written = (capacity - remaining).clamp(0, capacity) as usize;
        output.truncate(written);
        (output, length, remaining)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn regex(pattern: &str, text: &str, flags: u32) -> Regex {
        let mut status = 0;
        let mut parse = ParseError::default();
        let mut regex = Regex::open(
            &pattern.encode_utf16().collect::<Vec<_>>(),
            flags,
            &mut parse,
            &mut status,
        )
        .expect("system ICU available");
        regex.set_text(text.encode_utf16().collect(), &mut status);
        assert!(status <= 0);
        regex
    }
    #[test]
    fn oldnewios_native_icu_lookbehind_captures_utf16_and_find_next() {
        let expression = r#""(.*?)(?<!\\)"|'(.*?)(?<!\\)'|(\S+)"#;
        let regex = regex(expression, "\"a\\\"b\" '玩家🦜' tail", 0);
        let mut status = 0;
        assert_eq!(regex.count(&mut status), 3);
        assert!(regex.find(0, &mut status));
        assert_eq!(
            (regex.start(1, &mut status), regex.end(1, &mut status)),
            (1, 5)
        );
        assert!(regex.next(&mut status));
        assert_eq!(
            (regex.start(2, &mut status), regex.end(2, &mut status)),
            (8, 12)
        );
        assert!(regex.next(&mut status));
        assert_eq!(
            (regex.start(3, &mut status), regex.end(3, &mut status)),
            (14, 18)
        );
        assert!(!regex.next(&mut status));
        assert_eq!(status, 0);
    }
    #[test]
    fn oldnewios_native_icu_flags_nul_anchors_zero_width_and_errors() {
        let mut status = 0;
        let r = regex("^b", "a\nB\0b", 2 | 8); // CASE_INSENSITIVE | MULTILINE
        assert!(r.find(0, &mut status));
        assert_eq!(r.start(0, &mut status), 2);
        assert!(!r.find(3, &mut status)); // Starting mid-document must not move ^.
        let r = regex("\\x{0}", "a\0b", 0);
        assert!(r.find(0, &mut status));
        assert_eq!(r.start(0, &mut status), 1);
        let r = regex("(?=.)", "ab", 0);
        assert!(r.find(0, &mut status));
        assert!(r.next(&mut status));
        assert_eq!(r.start(0, &mut status), 1);
        assert!(!r.next(&mut status));
        let mut parse = ParseError::default();
        assert!(Regex::open(&[b'[' as u16], 0, &mut parse, &mut status).is_none());
        assert!(
            status > 0,
            "invalid syntax must fail instead of matching everything"
        );
    }
    #[test]
    fn oldnewios_native_icu_replacement_and_tail() {
        let r = regex("(a)", "1a2a3", 0);
        let mut status = 0;
        let mut output = Vec::new();
        assert!(r.find(0, &mut status));
        output.extend(
            r.append(
                Some(&"<$1>".encode_utf16().collect::<Vec<_>>()),
                64,
                &mut status,
            )
            .0,
        );
        assert!(r.next(&mut status));
        output.extend(
            r.append(
                Some(&"<$1>".encode_utf16().collect::<Vec<_>>()),
                64,
                &mut status,
            )
            .0,
        );
        output.extend(r.append(None, 64, &mut status).0);
        assert_eq!(String::from_utf16(&output).unwrap(), "1<a>2<a>3");
        assert!(status <= 0);
    }
}
