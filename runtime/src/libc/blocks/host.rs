/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Heap Blocks with a retained ObjC capture and an ordinary interpreted host
//! trampoline. They use the same copy/dispose/refcount ABI as guest Blocks.
use super::*;
use crate::{dyld::HostFunction,objc::{release,retain}};
fn dispose(env:&mut Environment,block:ConstVoidPtr){
    let descriptor=ConstVoidPtr::from_bits(env.mem.read(block.cast::<u32>()+4));
    let capture:id=env.mem.read(block.cast::<id>()+5);
    release(env,capture);env.mem.free(descriptor.cast_mut());
}
pub(crate) fn capture(env:&Environment,block:ConstVoidPtr)->id{env.mem.read(block.cast::<id>()+5)}
pub(crate) fn create(env:&mut Environment,capture:id,invoke:HostFunction)->ConstVoidPtr{
    let invoke=env.dyld.create_guest_function(&mut env.mem,"Host Block invocation",invoke).to_ptr();
    let dispose:HostFunction=&(dispose as fn(&mut Environment,ConstVoidPtr));
    let dispose=env.dyld.create_guest_function(&mut env.mem,"Host Block dispose",dispose).to_ptr();
    let descriptor=env.mem.alloc(16).cast::<u32>();
    for(i,v)in [0,24,0,dispose.to_bits()].into_iter().enumerate(){env.mem.write(descriptor+i as u32,v);}
    let class=env.objc.get_known_class("__NSMallocBlock",&mut env.mem);
    let block=env.mem.alloc(24).cast::<u32>();retain(env,capture);
    for(i,v)in [class.to_bits(),abi::NEEDS_FREE|abi::COPY_DISPOSE|1,0,invoke.to_bits(),descriptor.to_bits(),capture.to_bits()].into_iter().enumerate(){env.mem.write(block+i as u32,v);}
    block.cast_const().cast()
}
