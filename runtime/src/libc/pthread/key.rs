/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Darwin ARM32 thread-specific storage shared by libc and inline MRC users.
use crate::abi::GuestFunction;
use crate::dyld::{export_c_func, FunctionExports};
use crate::mem::{ConstVoidPtr, MutPtr, MutVoidPtr, Ptr};
use crate::{Environment, ThreadId};
use std::collections::HashMap;

// Darwin reserves the first 256 slots for system libraries and provides 512
// dynamically allocated keys. TPIDRURO points at this array, not pthread_t.
const FIRST_DYNAMIC_KEY: u32 = 256;
const SLOT_COUNT: u32 = 768;
type pthread_key_t = u32;

#[derive(Default)]
pub struct State {
    keys: Vec<Option<GuestFunction>>,
    tables: HashMap<ThreadId, MutPtr<MutVoidPtr>>,
    // A host/API boundary usually resumes the same guest thread. Cache only
    // the table's identity; slot values must always come from guest memory so
    // inline Darwin TSD access remains coherent with pthread_getspecific.
    current_table: Option<(ThreadId, MutPtr<MutVoidPtr>)>,
}

pub fn thread_pointer(env: &mut Environment) -> u32 {
    let thread = env.current_thread;
    if let Some((owner, table)) = env.libc_state.pthread.key.current_table {
        if owner == thread { return table.to_bits(); }
    }
    if let Some(&table) = env.libc_state.pthread.key.tables.get(&thread) {
        env.libc_state.pthread.key.current_table = Some((thread, table));
        return table.to_bits();
    }
    let table: MutPtr<MutVoidPtr> = env.mem.alloc(SLOT_COUNT * 4).cast();
    env.mem.bytes_at_mut(table.cast(), SLOT_COUNT * 4).fill(0);
    let pthread = super::thread::pthread_self(env);
    let errno = crate::libc::errno::__error(env);
    env.mem.write(table, pthread.cast());
    env.mem.write(table + 1, errno.cast());
    // Darwin's reserved Mach thread-self slot.
    env.mem.write(table + 3, Ptr::from_bits((thread + 1) as u32));
    env.libc_state.pthread.key.tables.insert(thread, table);
    env.libc_state.pthread.key.current_table = Some((thread, table));
    table.to_bits()
}

fn valid(env: &Environment, key: u32) -> bool {
    key.checked_sub(FIRST_DYNAMIC_KEY)
        .and_then(|idx| env.libc_state.pthread.key.keys.get(idx as usize))
        .is_some_and(Option::is_some)
}

pub(crate) fn pthread_key_create(env: &mut Environment, out: MutPtr<pthread_key_t>, destructor: GuestFunction) -> i32 {
    if out.is_null() { return 22; }
    let keys = &mut env.libc_state.pthread.key.keys;
    let idx = keys.iter().position(Option::is_none).unwrap_or(keys.len());
    if idx >= (SLOT_COUNT - FIRST_DYNAMIC_KEY) as usize { return 35; }
    if idx == keys.len() { keys.push(Some(destructor)); } else { keys[idx] = Some(destructor); }
    env.mem.write(out, FIRST_DYNAMIC_KEY + idx as u32);
    env.cpu.set_tsd_key_valid(FIRST_DYNAMIC_KEY + idx as u32, true);
    0
}

pub(crate) fn pthread_getspecific(env: &mut Environment, key: pthread_key_t) -> MutVoidPtr {
    if key >= SLOT_COUNT || (key >= FIRST_DYNAMIC_KEY && !valid(env, key)) { return Ptr::null(); }
    let table = MutPtr::<MutVoidPtr>::from_bits(thread_pointer(env));
    env.mem.read(table + key)
}

pub(crate) fn pthread_setspecific(env: &mut Environment, key: pthread_key_t, value: ConstVoidPtr) -> i32 {
    // The reserved range is also used by Apple's inline/private TSD helpers.
    if key >= SLOT_COUNT || (key >= FIRST_DYNAMIC_KEY && !valid(env, key)) { return 22; }
    let table = MutPtr::<MutVoidPtr>::from_bits(thread_pointer(env));
    env.mem.write(table + key, value.cast_mut());
    0
}

pub(crate) fn pthread_key_delete(env: &mut Environment, key: pthread_key_t) -> i32 {
    if !valid(env, key) { return 22; }
    env.libc_state.pthread.key.keys[(key - FIRST_DYNAMIC_KEY) as usize] = None;
    env.cpu.set_tsd_key_valid(key, false);
    let tables: Vec<_> = env.libc_state.pthread.key.tables.values().copied().collect();
    for table in tables { env.mem.write(table + key, MutVoidPtr::null()); }
    0
}

pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(pthread_key_create(_, _)),
    export_c_func!(pthread_getspecific(_)),
    export_c_func!(pthread_setspecific(_, _)),
    export_c_func!(pthread_key_delete(_)),
];
