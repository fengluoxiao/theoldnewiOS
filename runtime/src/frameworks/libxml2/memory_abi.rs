/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Libxml's memory entry points are public function-pointer variables.
use super::*;
use crate::{dyld::HostFunction, mem::ConstVoidPtr};
#[derive(Default)]
pub(super) struct State {
    variables: HashMap<&'static str, u32>,
}
fn variable(env: &mut Environment, name: &'static str, function: HostFunction) -> ConstVoidPtr {
    if let Some(&value) = env.framework_state.libxml2.memory.variables.get(name) {
        return ConstVoidPtr::from_bits(value);
    }
    let function = env.dyld.create_guest_function(&mut env.mem, name, function);
    let value: ConstVoidPtr = env
        .mem
        .alloc_and_write(function.to_ptr().to_bits())
        .cast_const()
        .cast();
    env.framework_state
        .libxml2
        .memory
        .variables
        .insert(name, value.to_bits());
    value
}
fn malloc(env: &mut Environment, size: u32) -> u32 {
    env.mem.alloc(size).to_bits()
}
fn realloc(env: &mut Environment, pointer: u32, size: u32) -> u32 {
    env.mem
        .realloc(MutVoidPtr::from_bits(pointer), size)
        .to_bits()
}
fn strdup(env: &mut Environment, text: u32) -> u32 {
    if text == 0 {
        return 0;
    }
    let bytes = read_guest_cstr(env, text);
    env.mem.alloc_and_write_cstr(&bytes).to_bits()
}
fn free_variable(env: &mut Environment) -> ConstVoidPtr {
    variable(
        env,
        "xmlFree",
        &(super::xmlFree as fn(&mut Environment, u32)),
    )
}
fn malloc_variable(env: &mut Environment) -> ConstVoidPtr {
    variable(
        env,
        "xmlMalloc",
        &(malloc as fn(&mut Environment, u32) -> u32),
    )
}
fn atomic_variable(env: &mut Environment) -> ConstVoidPtr {
    variable(
        env,
        "xmlMallocAtomic",
        &(malloc as fn(&mut Environment, u32) -> u32),
    )
}
fn realloc_variable(env: &mut Environment) -> ConstVoidPtr {
    variable(
        env,
        "xmlRealloc",
        &(realloc as fn(&mut Environment, u32, u32) -> u32),
    )
}
fn strdup_variable(env: &mut Environment) -> ConstVoidPtr {
    variable(
        env,
        "xmlMemStrdup",
        &(strdup as fn(&mut Environment, u32) -> u32),
    )
}
pub(super) const CONSTANTS: ConstantExports = &[
    ("_xmlFree", HostConstant::Custom(free_variable)),
    ("_xmlMalloc", HostConstant::Custom(malloc_variable)),
    ("_xmlMallocAtomic", HostConstant::Custom(atomic_variable)),
    ("_xmlRealloc", HostConstant::Custom(realloc_variable)),
    ("_xmlMemStrdup", HostConstant::Custom(strdup_variable)),
];
