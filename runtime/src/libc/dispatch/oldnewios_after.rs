/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! One timer worker for delayed GCD submissions. It only waits/enqueues;
//! callbacks run on their requested queue, never inside dispatch_after.
use super::*;
use crate::{dyld::HostFunction, environment::{ThreadBlock,ThreadId},
    libc::{blocks,semaphore::host_create_semaphore}, mem::Mem};
use std::time::Duration;

enum Work {Block(ConstVoidPtr),Function(GuestFunction,MutVoidPtr)}
struct Pending {when:u64,sequence:u64,queue:MutVoidPtr,queue_face:MutVoidPtr,work:Work}
#[derive(Default)]
pub(super) struct State {
    pending:Vec<Pending>,worker:Option<ThreadId>,park:MutVoidPtr,
    parked:bool,notified:bool,sequence:u64,
}
fn remaining(env:&Environment,when:u64)->Duration {
    let now=if (when as i64)<0 {
        std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default().as_nanos().min(i64::MAX as u128) as u64
    }else{env.startup_time.elapsed().as_nanos().min(i64::MAX as u128) as u64};
    let deadline=if (when as i64)<0{when.wrapping_neg()}else{when};
    Duration::from_nanos(deadline.saturating_sub(now))
}
fn enqueue(env:&mut Environment,when:u64,queue:MutVoidPtr,work:Work) {
    assert_ne!(when,DISPATCH_TIME_FOREVER,"dispatch_after requires a finite deadline");
    let queue=super::oldnewios_objects::queue_key(env,queue);
    assert!(!queue.is_null(),"dispatch_after requires a queue");
    let queue_face=super::oldnewios_objects::retained_queue(env,queue);
    let state=&mut env.libc_state.dispatch.after;
    let sequence=state.sequence;state.sequence=sequence.checked_add(1).expect("Dispatch timer sequence overflow");
    state.pending.push(Pending{when,sequence,queue,queue_face,work});
    if let Some(thread)=state.worker {
        if state.parked&&!state.notified {
            state.notified=true;let sem=state.park;env.sem_increment(sem.cast());
        }else if matches!(env.threads[thread].blocked_by,ThreadBlock::Sleeping(_)) {
            // A newly submitted earlier deadline interrupts only this timer
            // worker's sleep, preserving semaphore/lock waits elsewhere.
            env.threads[thread].blocked_by=ThreadBlock::NotBlocked;
        }
    }else{
        let park=host_create_semaphore(env,0).cast();
        env.libc_state.dispatch.after.park=park;
        let callback:HostFunction=&(worker as fn(&mut Environment,MutVoidPtr)->MutVoidPtr);
        let entry=env.dyld.create_guest_function(&mut env.mem,"GCD deadline worker",callback);
        let thread=env.new_thread(entry,MutVoidPtr::null(),Mem::SECONDARY_THREAD_DEFAULT_STACK_SIZE);
        env.libc_state.dispatch.after.worker=Some(thread);
    }
}
pub(super) fn block(env:&mut Environment,when:u64,queue:MutVoidPtr,block:MutVoidPtr) {
    if block.is_null(){return;}
    assert_ne!(when,DISPATCH_TIME_FOREVER,"dispatch_after requires a finite deadline");
    let owned=blocks::copy(env,block.cast_const());
    enqueue(env,when,queue,Work::Block(owned));
}
pub(super) fn function(env:&mut Environment,when:u64,queue:MutVoidPtr,context:MutVoidPtr,work:GuestFunction) {
    if work==GuestFunction::null_ptr(){return;}
    enqueue(env,when,queue,Work::Function(work,context));
}
fn worker(env:&mut Environment,_context:MutVoidPtr)->MutVoidPtr {
    loop {
        let next=env.libc_state.dispatch.after.pending.iter().enumerate()
            .map(|(index,item)|(remaining(env,item.when),item.sequence,index))
            .min_by_key(|&(duration,sequence,_)|(duration,sequence));
        let Some((delay,_,index))=next else{
            let state=&mut env.libc_state.dispatch.after;
            state.parked=true;state.notified=false;let park=state.park;
            env.sem_decrement(park.cast(),true);
            let state=&mut env.libc_state.dispatch.after;
            state.parked=false;state.notified=false;
            continue;
        };
        if !delay.is_zero(){
            let wall=(env.libc_state.dispatch.after.pending[index].when as i64)<0;
            env.sleep(if wall{delay.min(Duration::from_millis(100))}else{delay});
            continue;
        }
        let item=env.libc_state.dispatch.after.pending.swap_remove(index);
        match item.work {
            Work::Block(block)=>{
                super::oldnewios_main::block_on(env,item.queue,block.cast_mut(),false);
                blocks::release_block(env,block);
            },
            Work::Function(function,context)=>super::oldnewios_main::function_on(env,item.queue,context,function,false),
        }
        super::oldnewios_objects::release_dispatch(env,item.queue_face);
    }
}
