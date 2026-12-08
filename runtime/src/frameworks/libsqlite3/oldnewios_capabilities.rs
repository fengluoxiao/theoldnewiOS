/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Report capabilities of the same native SQLite engine used by connections.
use crate::{dyld::{export_c_func, FunctionExports}, mem::ConstPtr, Environment};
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
    if name.is_null() { return 0; }
    // Guest pointers must never be passed to native SQLite directly.
    let name = CString::new(env.mem.cstr_at(name)).unwrap();
    unsafe { rusqlite::ffi::sqlite3_compileoption_used(name.as_ptr()) }
}

pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(sqlite3_threadsafe()),
    export_c_func!(sqlite3_initialize()),
    export_c_func!(sqlite3_libversion_number()),
    export_c_func!(sqlite3_compileoption_used(_)),
];
