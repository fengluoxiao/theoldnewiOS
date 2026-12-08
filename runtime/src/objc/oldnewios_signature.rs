/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Real method signatures for host and guest methods, including inherited IMPs.
use super::{id, nil, Class, ClassHostObject, ObjC, IMP, SEL};
use crate::{mem::MutVoidPtr, Environment};
use std::any::TypeId;

pub(crate) mod encoding;

pub(crate) fn host_type<T: 'static>() -> Option<String> {
    if TypeId::of::<T>() == TypeId::of::<id>() {
        return Some("@".into());
    }
    if TypeId::of::<T>() == TypeId::of::<SEL>() {
        return Some(":".into());
    }
    encoding::rust_type(std::any::type_name::<T>())
}

pub(crate) fn lookup(env: &Environment, mut class: Class, selector: SEL) -> Option<String> {
    if selector.is_null() {
        return None;
    }
    while class != nil {
        let object = env
            .objc
            .get_host_object(class)?
            .as_any()
            .downcast_ref::<ClassHostObject>()?;
        if let Some(implementation) = object.methods.get(&selector) {
            if let Some(types) = object
                .guest_method_signatures
                .get(&selector)
                .filter(|p| !p.is_null())
            {
                return env.mem.cstr_at_utf8(*types).ok().map(str::to_owned);
            }
            return match implementation {
                IMP::Host(imp) => imp.objc_encoding(),
                IMP::Guest(_) => None,
            };
        }
        if object.superclass == class {
            break;
        }
        class = object.superclass;
    }
    None
}

pub(crate) fn for_class(env: &mut Environment, class: Class, selector: SEL) -> id {
    let Some(types) = lookup(env, class, selector) else {
        return nil;
    };
    let pointer = env.mem.alloc_and_write_cstr(types.as_bytes());
    let types: MutVoidPtr = pointer.cast();
    let signature: id = super::msg_class![env; NSMethodSignature signatureWithObjCTypes:types];
    env.mem.free(pointer.cast());
    signature
}

pub(crate) fn for_receiver(env: &mut Environment, receiver: id, selector: SEL) -> id {
    let class = ObjC::read_isa(receiver, &env.mem);
    for_class(env, class, selector)
}

pub(crate) fn send_stret(env: &mut Environment, buffer: MutVoidPtr, receiver: id, selector: SEL) {
    super::messages::objc_msgSend_stret(env, buffer, receiver, selector)
}
