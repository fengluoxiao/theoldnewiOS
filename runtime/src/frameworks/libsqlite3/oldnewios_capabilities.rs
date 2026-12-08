/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Report capabilities of the same native SQLite engine used by connections.
use crate::{
    dyld::{export_c_func, FunctionExports},
    mem::ConstPtr,
    Environment,
};
use std::ffi::CString;

pub fn sqlite3_threadsafe(_env: &mut Environment) -> i32 {
    unsafe { rusqlite::ffi::sqlite3_threadsafe() }
}

pub fn sqlite3_initialize(_env: &mut Environment) -> i32 {
    unsafe { rusqlite::ffi::sqlite3_initialize() }
}

pub fn sqlite3_libversion_number(_env: &mut Environment) -> i32 {
    unsafe { rusqlite::ffi::sqlite3_libversion_number() }
}

pub fn sqlite3_compileoption_used(env: &mut Environment, name: ConstPtr<u8>) -> i32 {
    if name.is_null() {
        return 0;
    }
    // Guest pointers must never be passed to native SQLite directly.
    let name = CString::new(env.mem.cstr_at(name)).unwrap();
    unsafe { rusqlite::ffi::sqlite3_compileoption_used(name.as_ptr()) }
}

pub fn sqlite3_bind_parameter_count(_env: &mut Environment, statement: u32) -> i32 {
    super::SQLITE_STATEMENTS
        .lock()
        .unwrap()
        .get(&statement)
        .map_or(0, |entry| entry.parameter_names.len() as i32)
}

pub fn sqlite3_bind_parameter_name(
    env: &mut Environment,
    statement: u32,
    index: i32,
) -> ConstPtr<u8> {
    let mut statements = super::SQLITE_STATEMENTS.lock().unwrap();
    let Some(entry) = statements.get_mut(&statement) else {
        return ConstPtr::null();
    };
    if index <= 0 {
        return ConstPtr::null();
    }
    let Some(Some(name)) = entry.parameter_names.get(index as usize - 1) else {
        return ConstPtr::null();
    };
    let pointer = *entry
        .parameter_name_ptrs
        .entry(index)
        .or_insert_with(|| env.mem.alloc_and_write_cstr(name.as_bytes()).to_bits());
    ConstPtr::from_bits(pointer)
}

pub fn sqlite3_bind_parameter_index(
    env: &mut Environment,
    statement: u32,
    name: ConstPtr<u8>,
) -> i32 {
    if name.is_null() {
        return 0;
    }
    let name = env.mem.cstr_at(name);
    let statements = super::SQLITE_STATEMENTS.lock().unwrap();
    let Some(entry) = statements.get(&statement) else {
        return 0;
    };
    entry
        .parameter_names
        .iter()
        .position(|candidate| {
            candidate
                .as_ref()
                .is_some_and(|candidate| candidate.as_bytes() == name)
        })
        .map_or(0, |index| index as i32 + 1)
}

pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(sqlite3_threadsafe()),
    export_c_func!(sqlite3_initialize()),
    export_c_func!(sqlite3_libversion_number()),
    export_c_func!(sqlite3_compileoption_used(_)),
    export_c_func!(sqlite3_bind_parameter_count(_)),
    export_c_func!(sqlite3_bind_parameter_name(_, _)),
    export_c_func!(sqlite3_bind_parameter_index(_, _)),
];
