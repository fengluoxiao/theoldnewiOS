/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use super::*;
use super::exception_ports::{self, Action};
use crate::mem::Ptr;
const KERN_INVALID_ARGUMENT: i32 = 4;
const KERN_INVALID_ADDRESS: i32 = 1;

pub(super) fn task_set_exception_ports(env:&mut Environment,task:task_t,mask:u32,port:u32,behavior:i32,flavor:i32)->i32 {
    let action=Action {port,behavior,flavor};
    if task!=MACH_TASK_SELF || !exception_ports::valid(mask,Some(action)) {return KERN_INVALID_ARGUMENT;}
    env.libc_state.mach_task.exceptions.set(mask,action);
    KERN_SUCCESS
}
fn writable(env:&Environment,ptr:u32,bytes:u32)->bool {
    ptr>=env.mem.null_segment_size() && env.mem.get_bytes_fallible(Ptr::from_bits(ptr),bytes)
        .is_some_and(|data| data.len()==bytes as usize)
}
#[allow(clippy::too_many_arguments)]
fn query(env:&mut Environment,task:task_t,mask:u32,masks:MutPtr<u32>,count:MutPtr<u32>,ports:MutPtr<u32>,behaviors:MutPtr<i32>,flavors:MutPtr<i32>,replacement:Option<Action>)->i32 {
    if task!=MACH_TASK_SELF || !exception_ports::valid(mask,replacement) {return KERN_INVALID_ARGUMENT;}
    if !writable(env,count.to_bits(),4) {return KERN_INVALID_ADDRESS;}
    let capacity:u32=env.mem.read(count);
    let mut table=env.libc_state.mach_task.exceptions.clone();
    let rows=if let Some(action)=replacement {table.swap(mask,capacity as usize,action)}
             else {table.get(mask,capacity as usize)};
    let bytes=rows.len() as u32*4;
    if bytes!=0 && [masks.to_bits(),ports.to_bits(),behaviors.to_bits(),flavors.to_bits()]
        .iter().any(|ptr| !writable(env,*ptr,bytes)) {return KERN_INVALID_ADDRESS;}
    for (index,(mask,action)) in rows.iter().enumerate() {
        let index=index as u32;
        env.mem.write(masks+index,*mask);env.mem.write(ports+index,action.port);
        env.mem.write(behaviors+index,action.behavior);env.mem.write(flavors+index,action.flavor);
    }
    env.mem.write(count,rows.len() as u32);
    if replacement.is_some() {env.libc_state.mach_task.exceptions=table;}
    KERN_SUCCESS
}
pub(super) fn task_get_exception_ports(env:&mut Environment,task:task_t,mask:u32,masks:MutPtr<u32>,count:MutPtr<u32>,ports:MutPtr<u32>,behaviors:MutPtr<i32>,flavors:MutPtr<i32>)->i32 {
    query(env,task,mask,masks,count,ports,behaviors,flavors,None)
}
#[allow(clippy::too_many_arguments)]
pub(super) fn task_swap_exception_ports(env:&mut Environment,task:task_t,mask:u32,port:u32,behavior:i32,flavor:i32,masks:MutPtr<u32>,count:MutPtr<u32>,ports:MutPtr<u32>,behaviors:MutPtr<i32>,flavors:MutPtr<i32>)->i32 {
    query(env,task,mask,masks,count,ports,behaviors,flavors,Some(Action {port,behavior,flavor}))
}
