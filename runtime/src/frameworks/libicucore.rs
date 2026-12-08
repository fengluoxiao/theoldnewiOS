/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! ARM32 ICU ABI adapters backed by the modern host's ICU engine.
#![allow(non_snake_case)]
mod native;
use crate::dyld::{export_c_func, FunctionExports, HostDylib};
use crate::mem::{ConstPtr, MutPtr};
use crate::Environment;
use std::collections::HashMap;

#[derive(Default)]
pub struct State {
    expressions: HashMap<u32, native::Regex>,
    next: u32,
}
fn status_in(env: &Environment, status: MutPtr<i32>) -> i32 {
    if status.is_null() {
        0
    } else {
        env.mem.read(status)
    }
}
fn status_out(env: &mut Environment, status: MutPtr<i32>, value: i32) {
    if !status.is_null() {
        env.mem.write(status, value);
    }
}
fn read_utf16(env: &Environment, pointer: ConstPtr<u16>, length: i32) -> Option<Vec<u16>> {
    if length < -1 || (pointer.is_null() && length != 0) {
        return None;
    }
    let mut result = Vec::new();
    for index in 0..if length < 0 {
        i32::MAX as u32
    } else {
        length as u32
    } {
        let value = env.mem.read(pointer + index);
        if length < 0 && value == 0 {
            break;
        }
        result.push(value);
    }
    Some(result)
}
fn with_regex<T>(
    env: &mut Environment,
    handle: u32,
    status: MutPtr<i32>,
    failure: T,
    call: impl FnOnce(&mut native::Regex, &mut i32) -> T,
) -> T {
    let mut error = status_in(env, status);
    if error > 0 {
        return failure;
    }
    let value = match env.framework_state.libicucore.expressions.get_mut(&handle) {
        Some(regex) => call(regex, &mut error),
        None => {
            error = 1;
            failure
        }
    };
    status_out(env, status, error);
    value
}
fn uregex_open(
    env: &mut Environment,
    pattern: ConstPtr<u16>,
    length: i32,
    flags: u32,
    parse: MutPtr<u8>,
    status: MutPtr<i32>,
) -> u32 {
    let mut error = status_in(env, status);
    if error > 0 {
        return 0;
    }
    let Some(pattern) = read_utf16(env, pattern, length) else {
        status_out(env, status, 1);
        return 0;
    };
    let mut native_parse = native::ParseError::default();
    let regex = native::Regex::open(&pattern, flags, &mut native_parse, &mut error);
    if !parse.is_null() {
        let mut bytes = Vec::with_capacity(72);
        bytes.extend(native_parse.line.to_le_bytes());
        bytes.extend(native_parse.offset.to_le_bytes());
        for unit in native_parse.pre.into_iter().chain(native_parse.post) {
            bytes.extend(unit.to_le_bytes());
        }
        env.mem.bytes_at_mut(parse, 72).copy_from_slice(&bytes);
    }
    status_out(env, status, error);
    let Some(regex) = regex else {
        return 0;
    };
    let state = &mut env.framework_state.libicucore;
    state.next = state
        .next
        .checked_add(4)
        .expect("ICU handle space exhausted");
    let handle = 0x9000_0000 | state.next;
    state.expressions.insert(handle, regex);
    handle
}
fn uregex_close(env: &mut Environment, handle: u32) {
    env.framework_state.libicucore.expressions.remove(&handle);
}
fn uregex_setText(
    env: &mut Environment,
    handle: u32,
    text: ConstPtr<u16>,
    length: i32,
    status: MutPtr<i32>,
) {
    if status_in(env, status) > 0 {
        return;
    }
    let Some(text) = read_utf16(env, text, length) else {
        status_out(env, status, 1);
        return;
    };
    with_regex(env, handle, status, (), |regex, error| {
        regex.set_text(text, error)
    });
}
fn uregex_groupCount(env: &mut Environment, handle: u32, status: MutPtr<i32>) -> i32 {
    with_regex(env, handle, status, 0, |r, e| r.count(e))
}
fn uregex_find(env: &mut Environment, handle: u32, start: i32, status: MutPtr<i32>) -> u32 {
    with_regex(env, handle, status, 0, |r, e| u32::from(r.find(start, e)))
}
fn uregex_findNext(env: &mut Environment, handle: u32, status: MutPtr<i32>) -> u32 {
    with_regex(env, handle, status, 0, |r, e| u32::from(r.next(e)))
}
fn uregex_start(env: &mut Environment, handle: u32, group: i32, status: MutPtr<i32>) -> i32 {
    with_regex(env, handle, status, -1, |r, e| r.start(group, e))
}
fn uregex_end(env: &mut Environment, handle: u32, group: i32, status: MutPtr<i32>) -> i32 {
    with_regex(env, handle, status, -1, |r, e| r.end(group, e))
}
fn uregex_reset(env: &mut Environment, handle: u32, index: i32, status: MutPtr<i32>) {
    with_regex(env, handle, status, (), |r, e| r.reset(index, e));
}
fn append(
    env: &mut Environment,
    handle: u32,
    replacement: Option<Vec<u16>>,
    destination: MutPtr<MutPtr<u16>>,
    capacity: MutPtr<i32>,
    status: MutPtr<i32>,
) -> i32 {
    if status_in(env, status) > 0 {
        return 0;
    }
    if destination.is_null() || capacity.is_null() {
        status_out(env, status, 1);
        return 0;
    }
    let buffer = env.mem.read(destination);
    let available = env.mem.read(capacity);
    if buffer.is_null() && available != 0 {
        status_out(env, status, 1);
        return 0;
    }
    let result = with_regex(env, handle, status, None, |r, e| {
        Some(r.append(replacement.as_deref(), available, e))
    });
    let Some((output, length, remaining)) = result else {
        return 0;
    };
    for (index, value) in output.iter().copied().enumerate() {
        env.mem.write(buffer + index as u32, value);
    }
    if remaining > 0 {
        env.mem.write(buffer + output.len() as u32, 0u16);
    }
    env.mem.write(destination, buffer + output.len() as u32);
    env.mem.write(capacity, remaining);
    length
}
fn uregex_appendReplacement(
    env: &mut Environment,
    handle: u32,
    replacement: ConstPtr<u16>,
    length: i32,
    destination: MutPtr<MutPtr<u16>>,
    capacity: MutPtr<i32>,
    status: MutPtr<i32>,
) -> i32 {
    if status_in(env, status) > 0 {
        return 0;
    }
    let Some(replacement) = read_utf16(env, replacement, length) else {
        status_out(env, status, 1);
        return 0;
    };
    append(
        env,
        handle,
        Some(replacement),
        destination,
        capacity,
        status,
    )
}
fn uregex_appendTail(
    env: &mut Environment,
    handle: u32,
    destination: MutPtr<MutPtr<u16>>,
    capacity: MutPtr<i32>,
    status: MutPtr<i32>,
) -> i32 {
    append(env, handle, None, destination, capacity, status)
}
pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(uregex_open(_, _, _, _, _)),
    export_c_func!(uregex_close(_)),
    export_c_func!(uregex_setText(_, _, _, _)),
    export_c_func!(uregex_groupCount(_, _)),
    export_c_func!(uregex_find(_, _, _)),
    export_c_func!(uregex_findNext(_, _)),
    export_c_func!(uregex_start(_, _, _)),
    export_c_func!(uregex_end(_, _, _)),
    export_c_func!(uregex_reset(_, _, _)),
    export_c_func!(uregex_appendReplacement(_, _, _, _, _, _)),
    export_c_func!(uregex_appendTail(_, _, _, _)),
];
pub const DYLIB: HostDylib = HostDylib {
    path: "/usr/lib/libicucore.A.dylib",
    aliases: &["/usr/lib/libicucore.dylib"],
    class_exports: &[],
    constant_exports: &[],
    function_exports: &[FUNCTIONS],
};

#[cfg(test)]
mod tests {
    use super::*;
    fn string(env: &mut Environment, text: &str) -> (MutPtr<u16>, i32) {
        let units: Vec<_> = text.encode_utf16().collect();
        let pointer = env.mem.alloc((units.len() as u32 + 1) * 2).cast::<u16>();
        for (index, unit) in units.iter().copied().chain([0]).enumerate() {
            env.mem.write(pointer + index as u32, unit);
        }
        (pointer, units.len() as i32)
    }
    #[test]
    fn oldnewios_icu_guest_abi_replacement_pointer_capacity_and_status() {
        let mut env = Environment::new_without_app(
            Default::default(),
            crate::image::Image::from_pixel_vec(vec![255; 4], (1, 1)),
        )
        .unwrap();
        let env = &mut env;
        let status = env.mem.alloc(4).cast::<i32>();
        env.mem.write(status, 0);
        let (pattern, length) = string(env, "(a)");
        let handle = uregex_open(
            env,
            pattern.cast_const(),
            length,
            0,
            MutPtr::null(),
            status,
        );
        assert_ne!(handle, 0);
        let (text, length) = string(env, "1a2a3");
        uregex_setText(
            env,
            handle,
            text.cast_const(),
            length,
            status,
        );
        let (replacement, length) = string(env, "<$1>");
        let output = env.mem.alloc(128).cast::<u16>();
        let cursor = env.mem.alloc(4).cast::<MutPtr<u16>>();
        let capacity = env.mem.alloc(4).cast::<i32>();
        env.mem.write(cursor, output);
        env.mem.write(capacity, 64);
        assert_eq!(uregex_find(env, handle, 0, status), 1);
        assert_eq!(
            uregex_appendReplacement(
                env,
                handle,
                replacement.cast_const(),
                length,
                cursor,
                capacity,
                status
            ),
            4
        );
        assert_eq!(env.mem.read(cursor), output + 4);
        assert_eq!(env.mem.read(capacity), 60);
        assert_eq!(env.mem.read(output + 4), 0);
        assert_eq!(uregex_findNext(env, handle, status), 1);
        uregex_appendReplacement(
            env,
            handle,
            replacement.cast_const(),
            length,
            cursor,
            capacity,
            status,
        );
        uregex_appendTail(env, handle, cursor, capacity, status);
        let actual: Vec<u16> = (0..9).map(|index| env.mem.read(output + index)).collect();
        assert_eq!(String::from_utf16(&actual).unwrap(), "1<a>2<a>3");
        assert_eq!(env.mem.read(cursor), output + 9);
        assert_eq!(env.mem.read(capacity), 55);
        assert_eq!(env.mem.read(output + 9), 0);
        env.mem.write(status, 5);
        assert_eq!(uregex_find(env, handle, 0, status), 0);
        assert_eq!(
            env.mem.read(status),
            5,
            "preexisting ICU failure is preserved"
        );
        env.mem.write(status, 0);
        uregex_close(env, handle);
        assert_eq!(uregex_groupCount(env, handle, status), 0);
        assert!(env.mem.read(status) > 0);
        assert!(env.framework_state.libicucore.expressions.is_empty());
        for pointer in [
            pattern.cast(),
            text.cast(),
            replacement.cast(),
            output.cast(),
            cursor.cast(),
            capacity.cast(),
            status.cast(),
        ] {
            env.mem.free(pointer);
        }
    }
}
