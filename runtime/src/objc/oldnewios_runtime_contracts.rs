/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Objective-C reflection and block IMPs, using the actual ARM32 metadata/ABI.
use super::{id, nil, Class, ClassHostObject, ObjC};
use crate::{
    abi::{CallFromGuest, GuestFunction},
    dyld::{export_c_func, FunctionExports},
    mem::{ConstPtr, ConstVoidPtr, MutPtr, MutVoidPtr, Ptr},
    Environment,
};
use std::collections::HashMap;

#[derive(Clone, Copy)]
struct BlockImp {
    block: ConstVoidPtr,
    stret: bool,
}
#[derive(Default)]
pub(super) struct State {
    next: u32,
    entries: HashMap<u32, BlockImp>,
    pointers: HashMap<u32, u32>,
    type_strings: HashMap<String, ConstPtr<u8>>,
}
struct BlockBridge {
    key: u32,
}
impl CallFromGuest for BlockBridge {
    fn call_from_guest(&self, env: &mut Environment) {
        let incoming = *env.cpu.regs();
        let entry = *env
            .objc
            .runtime_contracts
            .entries
            .get(&self.key)
            .expect("Invocation of an IMP after imp_removeBlock");
        // A callback may remove its own IMP. Own this invocation independently.
        let owned = crate::libc::blocks::copy(env, entry.block);
        let invoke: u32 = env.mem.read(owned.cast::<u32>() + 3);
        *env.cpu.regs_mut() = incoming;
        // Method: (self, _cmd, args). Block: (block, self, args). The two
        // leading words are replaced in place; stack and wide args stay put.
        let first = usize::from(entry.stret);
        env.cpu.regs_mut()[first + 1] = incoming[first];
        env.cpu.regs_mut()[first] = owned.to_bits();
        GuestFunction::from_addr_with_thumb_bit(invoke).call_without_pushing_stack_frame(env);
        let returned = *env.cpu.regs();
        crate::libc::blocks::release_block(env, owned);
        *env.cpu.regs_mut() = returned;
    }
}
pub(crate) fn imp_implementationWithBlock(
    env: &mut Environment,
    block: ConstVoidPtr,
) -> ConstVoidPtr {
    if block.is_null() {
        return Ptr::null();
    }
    let owned = crate::libc::blocks::copy(env, block);
    let flags: u32 = env.mem.read(owned.cast::<u32>() + 1);
    // BLOCK_USE_STRET describes the block's own compiled calling convention.
    // No generated guest code, JIT, selector-specific adapter or argument cap.
    let entry = BlockImp {
        block: owned,
        stret: flags & (1 << 29) != 0,
    };
    let key = env.objc.runtime_contracts.next;
    env.objc.runtime_contracts.next = key.checked_add(1).expect("Block IMP ID overflow");
    let bridge = Box::leak(Box::new(BlockBridge { key }));
    let function = env
        .dyld
        .create_guest_function(&mut env.mem, "Objective-C block IMP", bridge);
    let pointer = function.to_ptr();
    env.objc.runtime_contracts.entries.insert(key, entry);
    env.objc
        .runtime_contracts
        .pointers
        .insert(pointer.to_bits(), key);
    pointer
}
pub(crate) fn imp_getBlock(env: &mut Environment, imp: ConstVoidPtr) -> ConstVoidPtr {
    let state = &env.objc.runtime_contracts;
    state
        .pointers
        .get(&imp.to_bits())
        .and_then(|key| state.entries.get(key))
        .map_or(Ptr::null(), |entry| entry.block)
}
pub(crate) fn imp_removeBlock(env: &mut Environment, imp: ConstVoidPtr) -> bool {
    let Some(key) = env.objc.runtime_contracts.pointers.remove(&imp.to_bits()) else {
        return false;
    };
    let entry = env.objc.runtime_contracts.entries.remove(&key).unwrap();
    crate::libc::blocks::release_block(env, entry.block);
    true
}

fn own_ivars(env: &Environment, class: Class) -> Vec<(String, ConstVoidPtr)> {
    env.objc
        .get_host_object(class)
        .and_then(|o| o.as_any().downcast_ref::<ClassHostObject>())
        .map(|o| {
            o.ivar_metadata
                .iter()
                .map(|(name, &p)| (name.clone(), p))
                .collect()
        })
        .unwrap_or_default()
}
pub(crate) fn class_getInstanceVariable(
    env: &mut Environment,
    mut class: Class,
    name: ConstPtr<u8>,
) -> ConstVoidPtr {
    if name.is_null() {
        return Ptr::null();
    }
    let Ok(name) = env.mem.cstr_at_utf8(name).map(str::to_owned) else {
        return Ptr::null();
    };
    while class != nil {
        if let Some((_, pointer)) = own_ivars(env, class).into_iter().find(|(n, _)| n == &name) {
            return pointer;
        }
        let next = env.objc.get_superclass(class);
        if next == class {
            break;
        }
        class = next;
    }
    Ptr::null()
}
pub(crate) fn class_getClassVariable(
    env: &mut Environment,
    class: Class,
    name: ConstPtr<u8>,
) -> ConstVoidPtr {
    if class == nil {
        return Ptr::null();
    }
    class_getInstanceVariable(env, ObjC::read_isa(class, &env.mem), name)
}
pub(crate) fn class_copyIvarList(
    env: &mut Environment,
    class: Class,
    count: MutPtr<u32>,
) -> MutPtr<ConstVoidPtr> {
    let mut entries = own_ivars(env, class);
    // Raw metadata order is the declaration order, independent of HashMap order.
    entries.sort_by_key(|(_, p)| p.to_bits());
    if !count.is_null() {
        env.mem.write(count, entries.len() as u32);
    }
    if entries.is_empty() {
        return Ptr::null();
    }
    let out: MutPtr<ConstVoidPtr> = env.mem.alloc((entries.len() as u32 + 1) * 4).cast();
    for (i, (_, p)) in entries.iter().enumerate() {
        env.mem.write(out + i as u32, *p);
    }
    env.mem
        .write(out + entries.len() as u32, ConstVoidPtr::null());
    out
}
pub(crate) fn ivar_getName(env: &mut Environment, ivar: ConstVoidPtr) -> ConstPtr<u8> {
    if ivar.is_null() {
        Ptr::null()
    } else {
        env.mem.read(ivar.cast::<ConstPtr<u8>>() + 1)
    }
}
pub(crate) fn ivar_getTypeEncoding(env: &mut Environment, ivar: ConstVoidPtr) -> ConstPtr<u8> {
    if ivar.is_null() {
        Ptr::null()
    } else {
        env.mem.read(ivar.cast::<ConstPtr<u8>>() + 2)
    }
}
pub(crate) fn ivar_getOffset(env: &mut Environment, ivar: ConstVoidPtr) -> i32 {
    if ivar.is_null() {
        return 0;
    }
    let pointer: ConstPtr<u32> = env.mem.read(ivar.cast());
    env.mem.read(pointer) as i32
}
pub(crate) fn class_getIvarLayout(env: &mut Environment, class: Class) -> ConstPtr<u8> {
    env.objc
        .get_host_object(class)
        .and_then(|o| o.as_any().downcast_ref::<ClassHostObject>())
        .map_or(Ptr::null(), |o| o.ivar_ownership.0)
}
pub(crate) fn class_getWeakIvarLayout(env: &mut Environment, class: Class) -> ConstPtr<u8> {
    env.objc
        .get_host_object(class)
        .and_then(|o| o.as_any().downcast_ref::<ClassHostObject>())
        .map_or(Ptr::null(), |o| o.ivar_ownership.1)
}
#[derive(PartialEq)]
enum Ownership {
    Unknown,
    Unretained,
    Strong,
    Weak,
}
fn scanned(env: &Environment, layout: ConstPtr<u8>, word: u32) -> bool {
    if layout.is_null() {
        return false;
    }
    let mut position = 0;
    let mut cursor = 0;
    loop {
        let byte = env.mem.read(layout + cursor);
        if byte == 0 {
            return false;
        }
        cursor += 1;
        position += u32::from(byte >> 4);
        let end = position + u32::from(byte & 15);
        if word >= position && word < end {
            return true;
        }
        if word < end {
            return false;
        }
        position = end;
    }
}
fn ownership(env: &mut Environment, mut class: Class, ivar: ConstVoidPtr) -> Ownership {
    let offset = ivar_getOffset(env, ivar) as u32;
    while class != nil {
        let Some(host) = env
            .objc
            .get_host_object(class)
            .and_then(|o| o.as_any().downcast_ref::<ClassHostObject>())
        else {
            break;
        };
        if host.ivar_metadata.values().any(|&p| p == ivar) {
            let start = (host.instance_start + 3) & !3;
            if offset < start {
                return Ownership::Unknown;
            }
            let word = (offset - start) / 4;
            if scanned(env, host.ivar_ownership.0, word) {
                return Ownership::Strong;
            }
            if scanned(env, host.ivar_ownership.1, word) {
                return Ownership::Weak;
            }
            return if host.ivar_arc {
                Ownership::Unretained
            } else {
                Ownership::Unknown
            };
        }
        let next = host.superclass;
        if next == class {
            break;
        }
        class = next;
    }
    Ownership::Unknown
}
pub(crate) fn object_getIvar(env: &mut Environment, object: id, ivar: ConstVoidPtr) -> id {
    if object == nil || ivar.is_null() {
        return nil;
    }
    let offset = ivar_getOffset(env, ivar) as u32;
    let location = MutPtr::<id>::from_bits(object.to_bits() + offset);
    if ownership(env, ObjC::read_isa(object, &env.mem), ivar) == Ownership::Weak {
        super::weak::objc_loadWeak(env, location)
    } else {
        env.mem.read(location)
    }
}
fn set_ivar(
    env: &mut Environment,
    object: id,
    ivar: ConstVoidPtr,
    value: id,
    strong_default: bool,
) {
    if object == nil || ivar.is_null() {
        return;
    }
    let offset = ivar_getOffset(env, ivar) as u32;
    let location = MutPtr::<id>::from_bits(object.to_bits() + offset);
    match ownership(env, ObjC::read_isa(object, &env.mem), ivar) {
        Ownership::Weak => {
            super::weak::objc_storeWeak(env, location, value);
        }
        Ownership::Strong => super::objc_storeStrong(env, location, value),
        Ownership::Unknown if strong_default => super::objc_storeStrong(env, location, value),
        _ => env.mem.write(location, value),
    }
}
pub(crate) fn object_setIvar(env: &mut Environment, object: id, ivar: ConstVoidPtr, value: id) {
    set_ivar(env, object, ivar, value, false);
}
pub(crate) fn object_setIvarWithStrongDefault(
    env: &mut Environment,
    object: id,
    ivar: ConstVoidPtr,
    value: id,
) {
    set_ivar(env, object, ivar, value, true);
}
pub(crate) fn object_getInstanceVariable(
    env: &mut Environment,
    object: id,
    name: ConstPtr<u8>,
    out: MutPtr<id>,
) -> ConstVoidPtr {
    let ivar = if object == nil {
        Ptr::null()
    } else {
        class_getInstanceVariable(env, ObjC::read_isa(object, &env.mem), name)
    };
    let value = object_getIvar(env, object, ivar);
    if !out.is_null() {
        env.mem.write(out, value);
    }
    ivar
}
pub(crate) fn object_setInstanceVariable(
    env: &mut Environment,
    object: id,
    name: ConstPtr<u8>,
    value: id,
) -> ConstVoidPtr {
    if object == nil {
        return Ptr::null();
    }
    let ivar = class_getInstanceVariable(env, ObjC::read_isa(object, &env.mem), name);
    set_ivar(env, object, ivar, value, false);
    ivar
}
pub(crate) fn object_setInstanceVariableWithStrongDefault(
    env: &mut Environment,
    object: id,
    name: ConstPtr<u8>,
    value: id,
) -> ConstVoidPtr {
    if object == nil {
        return Ptr::null();
    }
    let ivar = class_getInstanceVariable(env, ObjC::read_isa(object, &env.mem), name);
    set_ivar(env, object, ivar, value, true);
    ivar
}

fn method_types(
    env: &mut Environment,
    method: ConstVoidPtr,
) -> Vec<super::oldnewios_signature::encoding::Type> {
    let types = super::method_getTypeEncoding(env, method);
    if types.is_null() {
        return Vec::new();
    }
    env.mem
        .cstr_at_utf8(types.cast())
        .ok()
        .and_then(|s| super::oldnewios_signature::encoding::method_types(s).ok())
        .unwrap_or_default()
}
pub(super) fn intern_type(env: &mut Environment, text: &str) -> ConstVoidPtr {
    if let Some(pointer) = env.objc.runtime_contracts.type_strings.get(text) {
        return pointer.cast();
    }
    let pointer = env.mem.alloc_and_write_cstr(text.as_bytes()).cast_const();
    env.objc
        .runtime_contracts
        .type_strings
        .insert(text.into(), pointer);
    pointer.cast()
}
fn write_string(env: &mut Environment, text: &str, out: MutPtr<u8>, size: u32) {
    if out.is_null() || size == 0 {
        return;
    }
    let length = text.len().min(size as usize - 1);
    env.mem
        .bytes_at_mut(out, length as u32)
        .copy_from_slice(&text.as_bytes()[..length]);
    env.mem.write(out + length as u32, 0u8);
}
fn write_type(env: &mut Environment, text: &str, out: MutPtr<u8>, size: u32) {
    if out.is_null() {
        return;
    }
    // libobjc encoding_get*Type copies min(length, capacity), then zero-pads
    // only remaining capacity. A truncated encoding need not be terminated.
    let bytes = env.mem.bytes_at_mut(out, size);
    bytes.fill(0);
    let count = text.len().min(size as usize);
    bytes[..count].copy_from_slice(&text.as_bytes()[..count]);
}
pub(crate) fn method_getNumberOfArguments(env: &mut Environment, method: ConstVoidPtr) -> u32 {
    method_types(env, method).len().saturating_sub(1) as u32
}
pub(crate) fn method_copyReturnType(env: &mut Environment, method: ConstVoidPtr) -> MutPtr<u8> {
    let types = method_types(env, method);
    let Some(t) = types.first() else {
        return Ptr::null();
    };
    env.mem.alloc_and_write_cstr(t.encoding.as_bytes())
}
pub(crate) fn method_copyArgumentType(
    env: &mut Environment,
    method: ConstVoidPtr,
    index: u32,
) -> MutPtr<u8> {
    let types = method_types(env, method);
    let Some(t) = types.get(index as usize + 1) else {
        return Ptr::null();
    };
    env.mem.alloc_and_write_cstr(t.encoding.as_bytes())
}
pub(crate) fn method_getReturnType(
    env: &mut Environment,
    method: ConstVoidPtr,
    out: MutPtr<u8>,
    size: u32,
) {
    let types = method_types(env, method);
    write_type(
        env,
        types.first().map_or("", |t| t.encoding.as_str()),
        out,
        size,
    );
}
pub(crate) fn method_getArgumentType(
    env: &mut Environment,
    method: ConstVoidPtr,
    index: u32,
    out: MutPtr<u8>,
    size: u32,
) {
    let types = method_types(env, method);
    write_type(
        env,
        types
            .get(index as usize + 1)
            .map_or("", |t| t.encoding.as_str()),
        out,
        size,
    );
}
fn attributes(env: &Environment, property: ConstVoidPtr) -> Vec<(String, String)> {
    if property.is_null() {
        return Vec::new();
    }
    let pointer: ConstPtr<u8> = env.mem.read(property.cast::<ConstPtr<u8>>() + 1);
    env.mem
        .cstr_at_utf8(pointer)
        .map(|text| {
            text.split(',')
                .filter(|a| !a.is_empty())
                .map(|a| (a[..1].into(), a[1..].into()))
                .collect()
        })
        .unwrap_or_default()
}
pub(crate) fn property_copyAttributeValue(
    env: &mut Environment,
    property: ConstVoidPtr,
    name: ConstPtr<u8>,
) -> MutPtr<u8> {
    if name.is_null() {
        return Ptr::null();
    }
    let Ok(name) = env.mem.cstr_at_utf8(name) else {
        return Ptr::null();
    };
    let Some((_, value)) = attributes(env, property)
        .into_iter()
        .find(|(key, _)| key == name)
    else {
        return Ptr::null();
    };
    env.mem.alloc_and_write_cstr(value.as_bytes())
}
pub(crate) fn property_copyAttributeList(
    env: &mut Environment,
    property: ConstVoidPtr,
    count: MutPtr<u32>,
) -> MutVoidPtr {
    let entries = attributes(env, property);
    if !count.is_null() {
        env.mem.write(count, entries.len() as u32);
    }
    if entries.is_empty() {
        return Ptr::null();
    }
    // Match libobjc's single malloc allocation: free(list) also owns strings.
    let header = (entries.len() as u32 + 1) * 8;
    let bytes = entries
        .iter()
        .map(|(a, b)| a.len() + b.len() + 2)
        .sum::<usize>() as u32;
    let base: MutPtr<u8> = env.mem.alloc(header + bytes).cast();
    let mut tail = header;
    for (i, (key, value)) in entries.iter().enumerate() {
        for (j, text) in [key, value].into_iter().enumerate() {
            let target = base + tail;
            write_string(env, text, target, text.len() as u32 + 1);
            env.mem.write(
                base.cast::<ConstPtr<u8>>() + ((i * 2 + j) as u32),
                target.cast_const(),
            );
            tail += text.len() as u32 + 1;
        }
    }
    env.mem
        .write(base.cast::<u32>() + entries.len() as u32 * 2, 0u32);
    env.mem
        .write(base.cast::<u32>() + entries.len() as u32 * 2 + 1, 0u32);
    base.cast()
}
pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(imp_implementationWithBlock(_)),
    export_c_func!(imp_getBlock(_)),
    export_c_func!(imp_removeBlock(_)),
    export_c_func!(class_getInstanceVariable(_, _)),
    export_c_func!(class_getClassVariable(_, _)),
    export_c_func!(ivar_getName(_)),
    export_c_func!(ivar_getTypeEncoding(_)),
    export_c_func!(ivar_getOffset(_)),
    export_c_func!(object_getInstanceVariable(_, _, _)),
    export_c_func!(object_setInstanceVariable(_, _, _)),
    export_c_func!(class_getIvarLayout(_)),
    export_c_func!(class_getWeakIvarLayout(_)),
    export_c_func!(object_getIvar(_, _)),
    export_c_func!(object_setIvar(_, _, _)),
    export_c_func!(object_setIvarWithStrongDefault(_, _, _)),
    export_c_func!(object_setInstanceVariableWithStrongDefault(_, _, _)),
    export_c_func!(method_getNumberOfArguments(_)),
    export_c_func!(method_copyReturnType(_)),
    export_c_func!(method_copyArgumentType(_, _)),
    export_c_func!(method_getReturnType(_, _, _)),
    export_c_func!(method_getArgumentType(_, _, _, _)),
    export_c_func!(property_copyAttributeValue(_, _)),
    export_c_func!(property_copyAttributeList(_, _)),
];
