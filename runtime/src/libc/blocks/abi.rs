/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Non-GC ARM32 Apple Blocks ABI, following clang's Block-ABI-Apple layout.
use crate::{
    abi::{CallFromHost, GuestFunction},
    mem::{ConstVoidPtr, MutVoidPtr},
    objc::{id, release, retain},
    Environment,
};
pub const NEEDS_FREE: u32 = 1 << 24;
pub const COPY_DISPOSE: u32 = 1 << 25;
pub const GLOBAL: u32 = 1 << 28;
const REFCOUNT: u32 = 0xffff;
fn word(env: &Environment, p: ConstVoidPtr, index: u32) -> u32 {
    env.mem.read(p.cast::<u32>() + index)
}
fn put(env: &mut Environment, p: ConstVoidPtr, index: u32, value: u32) {
    env.mem.write(p.cast_mut().cast::<u32>() + index, value);
}
fn increment(flags: u32) -> u32 {
    if flags & REFCOUNT == REFCOUNT {
        flags
    } else {
        flags + 1
    }
}
fn helper(env: &mut Environment, address: u32, dest: ConstVoidPtr, source: Option<ConstVoidPtr>) {
    if address == 0 {
        return;
    }
    let function = GuestFunction::from_addr_with_thumb_bit(address);
    if let Some(source) = source {
        let _: () = function.call_from_host(env, (dest.cast_mut(), source));
    } else {
        let _: () = function.call_from_host(env, (dest,));
    }
}
fn clone_bytes(env: &mut Environment, source: ConstVoidPtr, size: u32, minimum: u32) -> MutVoidPtr {
    assert!(
        size >= minimum,
        "Invalid ARM32 Block descriptor size {size}"
    );
    let _ = env.mem.bytes_at(source.cast::<u8>(), size);
    let dest = env.mem.alloc(size);
    env.mem.memmove(dest, source, size);
    dest
}
pub fn copy(env: &mut Environment, block: ConstVoidPtr) -> ConstVoidPtr {
    if block.is_null() {
        return block;
    }
    let flags = word(env, block, 1);
    if flags & NEEDS_FREE != 0 {
        put(env, block, 1, increment(flags));
        return block;
    }
    if flags & GLOBAL != 0 {
        return block;
    }
    let descriptor = ConstVoidPtr::from_bits(word(env, block, 4));
    let dest = clone_bytes(env, block, word(env, descriptor, 1), 20).cast_const();
    let class = env.objc.get_known_class("__NSMallocBlock", &mut env.mem);
    put(env, dest, 0, class.to_bits());
    put(env, dest, 1, (flags & !REFCOUNT) | NEEDS_FREE | 1);
    // Publish the heap header before any reentrant guest copy helper.
    if flags & COPY_DISPOSE != 0 {
        helper(env, word(env, descriptor, 2), dest, Some(block));
    }
    dest
}
pub fn release_block(env: &mut Environment, block: ConstVoidPtr) {
    if block.is_null() {
        return;
    }
    let flags = word(env, block, 1);
    let count = flags & REFCOUNT;
    if flags & NEEDS_FREE == 0 || count == REFCOUNT {
        return;
    }
    assert!(count != 0, "Over-release of heap Block");
    put(env, block, 1, flags - 1);
    if count != 1 {
        return;
    }
    if flags & COPY_DISPOSE != 0 {
        let descriptor = ConstVoidPtr::from_bits(word(env, block, 4));
        helper(env, word(env, descriptor, 3), block, None);
    }
    env.mem.free(block.cast_mut());
}
fn byref_copy(env: &mut Environment, object: ConstVoidPtr) -> ConstVoidPtr {
    if object.is_null() {
        return object;
    }
    let source = ConstVoidPtr::from_bits(word(env, object, 1));
    let flags = word(env, source, 2);
    if flags & NEEDS_FREE != 0 {
        put(env, source, 2, increment(flags));
        return source;
    }
    let size = word(env, source, 3);
    let dest = clone_bytes(
        env,
        source,
        size,
        if flags & COPY_DISPOSE != 0 { 24 } else { 16 },
    )
    .cast_const();
    put(env, dest, 2, (flags & !REFCOUNT) | NEEDS_FREE | 2); // stack owner + first heap capture
    put(env, dest, 1, dest.to_bits());
    put(env, source, 1, dest.to_bits());
    if flags & COPY_DISPOSE != 0 {
        helper(env, word(env, source, 4), dest, Some(source));
    }
    dest
}
fn byref_release(env: &mut Environment, object: ConstVoidPtr) {
    if object.is_null() {
        return;
    }
    let object = ConstVoidPtr::from_bits(word(env, object, 1));
    let flags = word(env, object, 2);
    let count = flags & REFCOUNT;
    if flags & NEEDS_FREE == 0 || count == REFCOUNT {
        return;
    }
    assert!(count != 0, "Over-release of heap __block storage");
    put(env, object, 2, flags - 1);
    if count != 1 {
        return;
    }
    if flags & COPY_DISPOSE != 0 {
        helper(env, word(env, object, 5), object, None);
    }
    env.mem.free(object.cast_mut());
}
pub fn object_assign(env: &mut Environment, dest: MutVoidPtr, object: ConstVoidPtr, flags: i32) {
    let value = if flags & 128 != 0 {
        object
    }
    // compiler byref helper owns this policy
    else if flags & 8 != 0 {
        byref_copy(env, object)
    } else if flags & 7 == 7 {
        copy(env, object)
    } else if flags & 7 == 3 && flags & 16 == 0 {
        retain(env, id::from_bits(object.to_bits()));
        object
    } else {
        object
    };
    env.mem.write(dest.cast::<ConstVoidPtr>(), value);
}
pub fn object_dispose(env: &mut Environment, object: ConstVoidPtr, flags: i32) {
    if flags & 8 != 0 {
        byref_release(env, object);
    } else if flags & (128 | 7) == 7 {
        release_block(env, object);
    } else if flags & (128 | 16 | 7) == 3 {
        release(env, id::from_bits(object.to_bits()));
    }
}
pub fn invoke(env: &mut Environment, block: id) {
    if block.is_null() {
        return;
    }
    let address = word(env, block.cast_const().cast(), 3);
    assert!(address != 0, "Block has a null invoke function");
    let function = GuestFunction::from_addr_with_thumb_bit(address);
    let _: () = function.call_from_host(env, (block,));
}
pub fn heap_retain(env: &mut Environment, block: id) -> id {
    let ptr = block.cast_const().cast();
    let flags = word(env, ptr, 1);
    if flags & NEEDS_FREE != 0 {
        put(env, ptr, 1, increment(flags));
    }
    block
}
pub fn refcount(env: &Environment, block: id) -> u32 {
    let flags = word(env, block.cast_const().cast(), 1);
    if flags & NEEDS_FREE != 0 {
        flags & REFCOUNT
    } else {
        u32::MAX
    }
}
