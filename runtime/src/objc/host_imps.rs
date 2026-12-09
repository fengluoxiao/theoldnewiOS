/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! An IMP is a callable snapshot of an implementation, not a method slot.
use super::IMP;
use crate::{mem::{ConstVoidPtr, Ptr}, Environment};

pub(super) fn to_guest_ptr(env: &mut Environment, imp: IMP) -> ConstVoidPtr {
    let host = match imp {
        IMP::Guest(function) => return function.to_ptr(),
        IMP::Host(host) => host,
    };
    // Reuse the same bridge after moving an implementation between selectors.
    // Never overwrite the meaning of an IMP the guest may already have saved.
    if let Some(pointer) = env.objc.imp_tokens.iter().find_map(|(&pointer, &existing)| {
        match existing {
            IMP::Host(other) if std::ptr::eq(host, other) => Some(pointer),
            _ => None,
        }
    }) {
        return Ptr::from_bits(pointer);
    }
    // Use the normal fixed host-call bridge. This is an SVC and a return,
    // exactly like exported system APIs; no guest code is translated.
    let function: crate::dyld::HostFunction = host;
    let pointer = env.dyld.create_guest_function(&mut env.mem, "Objective-C host IMP", function).to_ptr();
    env.objc.imp_tokens.insert(pointer.to_bits(), imp);
    pointer
}
