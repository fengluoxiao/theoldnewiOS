/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! URL text crosses the ABI; the host never opens a guest file here.
use super::ns_string;
use crate::{
    objc::{autorelease, id, msg, msg_class, nil, release},
    Environment,
};
#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_url_transform(
        operation: i32,
        input: *const std::ffi::c_char,
        base: *const std::ffi::c_char,
        directory: i32,
    ) -> *mut std::ffi::c_char;
    fn oldnewios_http_bytes_free(bytes: *mut std::ffi::c_void);
}
pub(super) fn transform(
    env: &mut Environment,
    operation: i32,
    input: id,
    base: id,
    directory: bool,
) -> id {
    let input = if input == nil {
        None
    } else {
        Some(ns_string::to_rust_string(env, input).into_owned())
    };
    let base = if base == nil {
        None
    } else {
        let text: id = msg![env;base absoluteString];
        Some(ns_string::to_rust_string(env, text).into_owned())
    };
    let Some(result) = native(env, operation, input, base, directory) else {
        return nil;
    };
    let text = ns_string::from_rust_string(env, result);
    let url: id = msg_class![env;NSURL alloc];
    let url: id = msg![env;url initWithString:text];
    release(env, text);
    autorelease(env, url)
}
pub(super) fn path(env: &mut Environment, url: id) -> id {
    let value: id = msg![env;url absoluteString];
    let value = ns_string::to_rust_string(env, value).into_owned();
    let Some(value) = native(env, 3, None, Some(value), false) else {
        return nil;
    };
    let value = ns_string::from_rust_string(env, value);
    autorelease(env, value)
}
pub(super) fn decode_file(env: &mut Environment, value: id) -> id {
    let value = ns_string::to_rust_string(env, value).into_owned();
    let Some(value) = native(env, 3, None, Some(value), false) else {
        return nil;
    };
    let value = ns_string::from_rust_string(env, value);
    autorelease(env, value)
}
pub(super) fn file_absolute(env: &mut Environment, path: id, working_directory: &str) -> id {
    let path = ns_string::to_rust_string(env, path).into_owned();
    let directory = path.ends_with('/');
    let path = if path.starts_with('/') {
        path
    } else {
        format!("{working_directory}/{path}")
    };
    let Some(value) = native(env, 4, Some(path), None, directory) else {
        return nil;
    };
    let value = ns_string::from_rust_string(env, value);
    autorelease(env, value)
}
fn native(
    env: &mut Environment,
    operation: i32,
    input: Option<String>,
    base: Option<String>,
    directory: bool,
) -> Option<String> {
    #[cfg(target_os = "ios")]
    let result = {
        use std::ffi::{CStr, CString};
        let input = match input.map(CString::new).transpose() {
            Ok(value) => value,
            Err(_) => return None,
        };
        let base = match base.map(CString::new).transpose() {
            Ok(value) => value,
            Err(_) => return None,
        };
        env.on_parent_stack_in_coroutine(move |_, _| unsafe {
            let result = oldnewios_url_transform(
                operation,
                input.as_ref().map_or(std::ptr::null(), |v| v.as_ptr()),
                base.as_ref().map_or(std::ptr::null(), |v| v.as_ptr()),
                directory as i32,
            );
            if result.is_null() {
                None
            } else {
                let value = CStr::from_ptr(result).to_string_lossy().into_owned();
                oldnewios_http_bytes_free(result.cast());
                Some(value)
            }
        })
    };
    #[cfg(not(target_os = "ios"))]
    let result: Option<String> = {
        let _ = (operation, input, base, directory);
        None
    };
    result
}
