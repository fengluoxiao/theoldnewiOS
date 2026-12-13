/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Queue ownership survives asynchronous start returns and suspended/dependent
//! entries. Guest workers run off the main thread; only mainQueue is pumped
//! from the main NSRunLoop. A synchronous operation may serialize its worker;
//! asynchronous operations can overlap up to maxConcurrentOperationCount.
use super::*;
use crate::{
    abi::GuestFunction,
    dyld::HostFunction,
    mem::{Mem, MutVoidPtr},
    ThreadId,
};
use std::{collections::HashMap, time::Duration};
#[derive(Default)]
pub struct State {
    main_queue: id,
    dispatch_main_queue: id,
    current: HashMap<ThreadId, id>,
}
pub(super) fn enqueue_dispatch_main(env: &mut Environment, operation: id) {
    let mut queue = env
        .framework_state
        .foundation
        .ns_operation
        .dispatch_main_queue;
    if queue == nil {
        queue = msg_class![env; NSOperationQueue new];
        let host = env.objc.borrow_mut::<NSOperationQueueHostObject>(queue);
        host.main = true;
        host.max_concurrent_operations = 1;
        env.framework_state
            .foundation
            .ns_operation
            .dispatch_main_queue = queue;
    }
    enqueue(env, queue, operation);
}
pub(super) fn main_queue(env: &mut Environment) -> id {
    let existing = env.framework_state.foundation.ns_operation.main_queue;
    if existing != nil {
        return existing;
    }
    let queue: id = msg_class![env;NSOperationQueue new];
    let h = env.objc.borrow_mut::<NSOperationQueueHostObject>(queue);
    h.main = true;
    h.max_concurrent_operations = 1;
    env.framework_state.foundation.ns_operation.main_queue = queue;
    let name = get_static_str(env, "NSOperationQueue Main Queue");
    () = msg![env;queue setName:name];
    queue
}
pub(super) fn current_queue(env: &mut Environment) -> id {
    env.framework_state
        .foundation
        .ns_operation
        .current
        .get(&env.current_thread)
        .copied()
        .unwrap_or_else(|| {
            if env.current_thread == 0 {
                main_queue(env)
            } else {
                nil
            }
        })
}
pub(super) fn snapshot(env: &mut Environment, queue: id) -> Vec<id> {
    let array = env
        .objc
        .borrow::<NSOperationQueueHostObject>(queue)
        .operations;
    let count: usize = msg![env;array count];
    let mut operations = Vec::with_capacity(count);
    for i in 0..count {
        let op: id = msg![env;array objectAtIndex:i];
        retain(env, op);
        operations.push(op);
    }
    operations
}
pub(super) fn complete(env: &mut Environment, operation: id) {
    let h = env.objc.borrow_mut::<NSOperationHostObject>(operation);
    // A queued operation is detached from its queue before its completion
    // callback is dispatched. Base -start also serves unqueued operations.
    if h.owner_queue != nil {
        return;
    }
    if h.completion_called {
        return;
    }
    h.completion_called = true;
    let block = h.completion_block;
    if block == nil {
        return;
    }
    // The callback may replace its completion block, release the operation or
    // submit more work. Keep this invocation's block alive independently.
    let block = blocks::copy(env, block.cast_const().cast());
    // Detaching the operation drops the queue's last retain. A callback that
    // weakly captures the operation must still be able to read its result.
    retain(env, operation);
    let payload = env.mem.alloc(8).cast::<u32>();
    env.mem.write(payload, operation.to_bits());
    env.mem.write(payload + 1, block.to_bits());
    let f: HostFunction = &(completion_worker as fn(&mut Environment, MutVoidPtr) -> MutVoidPtr);
    let entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__OldNewiOSOperationCompletion", f);
    env.new_thread(
        entry,
        payload.cast(),
        Mem::SECONDARY_THREAD_DEFAULT_STACK_SIZE,
    );
}
fn completion_worker(env: &mut Environment, data: MutVoidPtr) -> MutVoidPtr {
    let payload = data.cast::<u32>();
    let operation = id::from_bits(env.mem.read(payload));
    let block = MutVoidPtr::from_bits(env.mem.read(payload + 1));
    env.mem.free(data);
    let pool: id = msg_class![env;NSAutoreleasePool new];
    blocks::invoke(env, block.cast());
    blocks::release_block(env, block.cast_const());
    release(env, operation);
    release(env, pool);
    MutVoidPtr::null()
}
pub(super) fn enqueue(env: &mut Environment, queue: id, operation: id) {
    if operation == nil {
        return;
    }
    let finished: bool = msg![env;operation isFinished];
    let executing: bool = msg![env;operation isExecuting];
    let owner = env
        .objc
        .borrow::<NSOperationHostObject>(operation)
        .owner_queue;
    assert!(
        !finished && !executing && owner == nil,
        "NSOperation cannot be enqueued twice or after starting"
    );
    env.objc
        .borrow_mut::<NSOperationHostObject>(operation)
        .owner_queue = queue;
    let array = env
        .objc
        .borrow::<NSOperationQueueHostObject>(queue)
        .operations;
    () = msg![env;array addObject:operation]; // array owns the queued operation
    ensure_worker(env, queue);
}
pub(super) fn ensure_worker(env: &mut Environment, queue: id) {
    let h = env.objc.borrow_mut::<NSOperationQueueHostObject>(queue);
    if h.main || h.worker_running {
        return;
    }
    h.worker_running = true;
    retain(env, queue); // the scheduling thread owns the queue until it drains
    let f: HostFunction = &(worker as fn(&mut Environment, MutVoidPtr) -> MutVoidPtr);
    let entry: GuestFunction =
        env.dyld
            .create_guest_function(&mut env.mem, "__OldNewiOSOperationQueueWorker", f);
    env.new_thread(
        entry,
        queue.cast(),
        Mem::SECONDARY_THREAD_DEFAULT_STACK_SIZE,
    );
}
fn worker(env: &mut Environment, data: MutVoidPtr) -> MutVoidPtr {
    let queue: id = data.cast();
    let thread = env.current_thread;
    let previous = env
        .framework_state
        .foundation
        .ns_operation
        .current
        .insert(thread, queue);
    loop {
        let pool: id = msg_class![env;NSAutoreleasePool new];
        drain(env, queue);
        let array = env
            .objc
            .borrow::<NSOperationQueueHostObject>(queue)
            .operations;
        let count: usize = msg![env;array count];
        release(env, pool);
        let streaming = env
            .objc
            .borrow::<NSOperationQueueHostObject>(queue)
            .stream_clients
            != 0;
        if count == 0 && !streaming {
            break;
        }
        env.sleep(Duration::from_millis(if count == 0 { 16 } else { 2 }));
    }
    env.objc
        .borrow_mut::<NSOperationQueueHostObject>(queue)
        .worker_running = false;
    // Pool cleanup may submit new operations to the same queue.
    let count: usize = msg![env;queue operationCount];
    if count != 0 {
        ensure_worker(env, queue);
    }
    let state = &mut env.framework_state.foundation.ns_operation;
    state.current.remove(&thread);
    if let Some(previous) = previous {
        state.current.insert(thread, previous);
    }
    release(env, queue);
    MutVoidPtr::null()
}
fn remove_finished(env: &mut Environment, queue: id, operation: id) {
    env.objc
        .borrow_mut::<NSOperationQueueHostObject>(queue)
        .started
        .remove(&operation);
    env.objc
        .borrow_mut::<NSOperationHostObject>(operation)
        .owner_queue = nil;
    let array = env
        .objc
        .borrow::<NSOperationQueueHostObject>(queue)
        .operations;
    () = msg![env;array removeObject:operation];
    complete(env, operation);
}
fn drain(env: &mut Environment, queue: id) {
    if env.objc.borrow::<NSOperationQueueHostObject>(queue).pumping {
        return;
    }
    env.objc
        .borrow_mut::<NSOperationQueueHostObject>(queue)
        .pumping = true;
    let snapshot = snapshot(env, queue);
    let mut ordered = Vec::with_capacity(snapshot.len());
    for &op in &snapshot {
        let priority: i32 = msg![env;op queuePriority];
        ordered.push((priority, op));
    }
    ordered.sort_by_key(|&(priority, _)| std::cmp::Reverse(priority));
    // Reap every completion before deciding how many more async operations fit.
    for &(_, op) in &ordered {
        let finished: bool = msg![env;op isFinished];
        if finished {
            remove_finished(env, queue, op);
        }
    }
    for (_, op) in ordered {
        if env.objc.borrow::<NSOperationHostObject>(op).owner_queue != queue {
            continue;
        }
        let h = env.objc.borrow::<NSOperationQueueHostObject>(queue);
        let maximum = if h.max_concurrent_operations < 0 {
            usize::MAX
        } else {
            h.max_concurrent_operations as usize
        };
        if h.suspended || h.started.contains(&op) || h.started.len() >= maximum {
            continue;
        }
        let ready: bool = msg![env;op isReady];
        let cancelled: bool = msg![env;op isCancelled];
        if !ready && !cancelled {
            continue;
        }
        env.objc
            .borrow_mut::<NSOperationQueueHostObject>(queue)
            .started
            .insert(op);
        let pool: id = msg_class![env;NSAutoreleasePool new];
        () = msg![env;op start];
        release(env, pool);
        let finished: bool = msg![env;op isFinished];
        if finished {
            remove_finished(env, queue, op);
        }
    }
    for op in snapshot {
        release(env, op);
    }
    env.objc
        .borrow_mut::<NSOperationQueueHostObject>(queue)
        .pumping = false;
}
pub(crate) fn pump_main(env: &mut Environment) {
    if env.current_thread != 0 {
        return;
    }
    let queue = env.framework_state.foundation.ns_operation.main_queue;
    let dispatch = env
        .framework_state
        .foundation
        .ns_operation
        .dispatch_main_queue;
    if queue == nil && dispatch == nil {
        return;
    }
    // Dispatch jobs have private ownership so cancellation/suspension of
    // NSOperationQueue.mainQueue cannot consume GCD callbacks. On the main
    // thread currentQueue still exposes the public Foundation main queue.
    let visible = main_queue(env);
    let previous = env
        .framework_state
        .foundation
        .ns_operation
        .current
        .insert(0, visible);
    if queue != nil {
        drain(env, queue);
    }
    if dispatch != nil {
        drain(env, dispatch);
    }
    let state = &mut env.framework_state.foundation.ns_operation;
    state.current.remove(&0);
    if let Some(previous) = previous {
        state.current.insert(0, previous);
    }
}
pub(super) fn wait_tick(env: &mut Environment) {
    pump_main(env);
    env.sleep(Duration::from_millis(2));
}
