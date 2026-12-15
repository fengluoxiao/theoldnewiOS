/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Apple Blocks runtime, using ARM32 layouts and real ObjC block classes.
use crate::{
    dyld::{export_c_func, ConstantExports, FunctionExports, HostConstant},
    mem::{ConstVoidPtr, MutVoidPtr},
    objc::{id, objc_classes, ClassExports, NSZonePtr},
    Environment,
};
mod abi;
pub(crate) mod host;
pub use abi::{copy, invoke, release_block};
fn stack_class(env: &mut Environment) -> ConstVoidPtr {
    env.objc
        .get_known_class("__NSStackBlock", &mut env.mem)
        .cast_const()
        .cast()
}
fn global_class(env: &mut Environment) -> ConstVoidPtr {
    env.objc
        .get_known_class("__NSGlobalBlock", &mut env.mem)
        .cast_const()
        .cast()
}
fn malloc_class(env: &mut Environment) -> ConstVoidPtr {
    env.objc
        .get_known_class("__NSMallocBlock", &mut env.mem)
        .cast_const()
        .cast()
}
pub const CONSTANTS: ConstantExports = &[
    ("__NSConcreteStackBlock", HostConstant::Custom(stack_class)),
    (
        "__NSConcreteGlobalBlock",
        HostConstant::Custom(global_class),
    ),
    (
        "__NSConcreteMallocBlock",
        HostConstant::Custom(malloc_class),
    ),
];
pub fn class_name(symbol: &str) -> Option<&'static str> {
    match symbol {
        "__NSConcreteStackBlock" => Some("__NSStackBlock"),
        "__NSConcreteGlobalBlock" => Some("__NSGlobalBlock"),
        "__NSConcreteMallocBlock" => Some("__NSMallocBlock"),
        _ => None,
    }
}
fn _Block_copy(env: &mut Environment, block: ConstVoidPtr) -> ConstVoidPtr {
    copy(env, block)
}
fn _Block_release(env: &mut Environment, block: ConstVoidPtr) {
    release_block(env, block);
}
fn _Block_object_assign(env: &mut Environment, dest: MutVoidPtr, object: ConstVoidPtr, flags: i32) {
    abi::object_assign(env, dest, object, flags);
}
fn _Block_object_dispose(env: &mut Environment, object: ConstVoidPtr, flags: i32) {
    abi::object_dispose(env, object, flags);
}
pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(_Block_copy(_)),
    export_c_func!(_Block_release(_)),
    export_c_func!(_Block_object_assign(_, _, _)),
    export_c_func!(_Block_object_dispose(_, _)),
];
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation NSBlock:NSObject
- (id)retain {abi::heap_retain(env,this)}
- (())release {release_block(env,this.cast_const().cast());}
- (id)copyWithZone:(NSZonePtr)_zone {copy(env,this.cast_const().cast()).cast_mut().cast()}
- (u32)retainCount {abi::refcount(env,this)}
@end
@implementation __NSStackBlock:NSBlock
@end
@implementation __NSGlobalBlock:NSBlock
@end
@implementation __NSMallocBlock:NSBlock
@end
};
