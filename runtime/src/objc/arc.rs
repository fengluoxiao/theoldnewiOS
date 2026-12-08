/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! ARC's unoptimized ownership convention. Callees really autorelease and
//! callers really retain; no native instruction-pattern elision is required.
//! Values are ObjC objects, never UTF-8 class names.
use crate::{
    mem::MutVoidPtr,
    objc::{autorelease, id, msg_class, release, retain},
    Environment,
};
pub fn retain_return(env: &mut Environment, object: id) -> id {
    retain(env, object)
}
pub fn autorelease_return(env: &mut Environment, object: id) -> id {
    autorelease(env, object)
}
pub fn retain_autorelease_return(env: &mut Environment, object: id) -> id {
    retain(env, object);
    autorelease(env, object)
}
pub fn pool_push(env: &mut Environment) -> MutVoidPtr {
    let pool: id = msg_class![env;NSAutoreleasePool new];
    pool.cast()
}
pub fn pool_pop(env: &mut Environment, token: MutVoidPtr) {
    release(env, token.cast());
}
