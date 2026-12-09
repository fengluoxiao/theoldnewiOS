/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */

use super::ns_string::get_static_str;
use crate::libc::blocks;
use crate::Environment;
use std::collections::HashSet;
mod scheduling;
pub use scheduling::State;
pub(crate) fn pump(env: &mut Environment) {
    scheduling::pump_main(env);
}
pub(crate) fn enqueue_dispatch_main(env: &mut Environment, operation: id) {
    scheduling::enqueue_dispatch_main(env, operation);
}
// Continuous producers keep one queue worker while subscribed, rather than
// allocating a coroutine for every sensor sample. The producer owns the queue.
pub(crate) fn retain_stream(env: &mut Environment, queue: id) {
    env.objc
        .borrow_mut::<NSOperationQueueHostObject>(queue)
        .stream_clients += 1;
}
pub(crate) fn release_stream(env: &mut Environment, queue: id) {
    let h = env.objc.borrow_mut::<NSOperationQueueHostObject>(queue);
    assert!(h.stream_clients > 0);
    h.stream_clients -= 1;
}

use crate::objc::{
    autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports, HostObject,
    NSZonePtr, SEL,
};

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
enum OperationState {
    #[default]
    Ready,
    Executing,
    Finished,
}

#[derive(Debug, Default)]
struct NSOperationHostObject {
    // State tracking
    state: OperationState,
    cancelled: bool,

    // Dependencies
    dependencies: id,

    // Completion block
    completion_block: id,
    completion_called: bool,
    execution_blocks: Vec<id>,
    owner_queue: id,

    // Properties
    name: id,
    queue_priority: i32,

    // NSInvocationOperation specific fields
    target: id,
    selector: Option<SEL>,
    arg: id,
    invocation: id,
}

impl HostObject for NSOperationHostObject {}

#[derive(Debug, Default)]
struct NSOperationQueueHostObject {
    operations: id, // NSMutableArray of operations
    suspended: bool,
    max_concurrent_operations: i32,
    started: HashSet<id>,
    worker_running: bool,
    stream_clients: usize,
    main: bool,
    pumping: bool,
    name: id,
}

impl HostObject for NSOperationQueueHostObject {}

pub const CLASSES: ClassExports = objc_classes! {

(env, this, _cmd);

@implementation NSOperation: NSObject

+ (id)allocWithZone:(NSZonePtr)_zone {
    let host_object = Box::new(NSOperationHostObject::default());
    env.objc.alloc_object(this, host_object, &mut env.mem)
}

- (id)init {
    this
}

- (())dealloc {
    // Extract all properties to temporary variables to avoid borrow checker
    // conflicts
    let (deps, completion, name, target, arg, invocation) = {
        let host_object = env.objc.borrow::<NSOperationHostObject>(this);
        (
            host_object.dependencies,
            host_object.completion_block,
            host_object.name,
            host_object.target,
            host_object.arg,
            host_object.invocation,
        )
    };

    release(env, deps);
    blocks::release_block(env, completion.cast_const().cast());
    let execution_blocks=std::mem::take(&mut env.objc.borrow_mut::<NSOperationHostObject>(this).execution_blocks);
    for block in execution_blocks {blocks::release_block(env,block.cast_const().cast());}
    release(env, name);
    release(env, target);
    release(env, arg);
    release(env, invocation);

    env.objc.dealloc_object(this, &mut env.mem)
}

// MARK: - Execution

- (())start {
    // Check if already executing or finished
    let state = env.objc.borrow::<NSOperationHostObject>(this).state;
    if state != OperationState::Ready {
        return;
    }
    retain(env,this);

    // Check if cancelled before starting
    let cancelled = env.objc.borrow::<NSOperationHostObject>(this).cancelled;
    if cancelled {
        let finished_str: id = get_static_str(env, "isFinished");

        () = msg![env; this willChangeValueForKey:finished_str];
        env.objc.borrow_mut::<NSOperationHostObject>(this).state = OperationState::Finished;
        () = msg![env; this didChangeValueForKey:finished_str];
        scheduling::complete(env,this);
        release(env,this);
        return;
    }

    let ready:bool=msg![env;this isReady];
    if !ready {release(env,this);return;}

    // Transition to executing
    let executing_str: id = get_static_str(env, "isExecuting");

    () = msg![env; this willChangeValueForKey:executing_str];
    env.objc.borrow_mut::<NSOperationHostObject>(this).state = OperationState::Executing;
    () = msg![env; this didChangeValueForKey:executing_str];

    // Execute main
    () = msg![env; this main];

    // Transition to finished
    let finished_str: id = get_static_str(env, "isFinished");
    let executing_str_2: id = get_static_str(env, "isExecuting");

    () = msg![env; this willChangeValueForKey:executing_str_2];
    () = msg![env; this willChangeValueForKey:finished_str];
    env.objc.borrow_mut::<NSOperationHostObject>(this).state = OperationState::Finished;
    () = msg![env; this didChangeValueForKey:executing_str_2];
    () = msg![env; this didChangeValueForKey:finished_str];

    scheduling::complete(env,this);
    release(env,this);
}

- (())main {
    // Base implementation does nothing - subclasses override this
}

// MARK: - Cancellation

- (())cancel {
    let was_cancelled = env.objc.borrow::<NSOperationHostObject>(this).cancelled;
    if !was_cancelled {
        let cancelled_str: id = get_static_str(env, "isCancelled");

        () = msg![env; this willChangeValueForKey:cancelled_str];
        env.objc.borrow_mut::<NSOperationHostObject>(this).cancelled = true;
        () = msg![env; this didChangeValueForKey:cancelled_str];
    }
}

- (bool)isCancelled {
    env.objc.borrow::<NSOperationHostObject>(this).cancelled
}

// MARK: - State queries

- (bool)isReady {
    let state = env.objc.borrow::<NSOperationHostObject>(this).state;
    if state != OperationState::Ready {
        return false;
    }

    // Check if all dependencies are finished
    let deps = env.objc.borrow::<NSOperationHostObject>(this).dependencies;
    if deps != nil {
        let count: usize = msg![env; deps count];
        for i in 0..count {
            let dep: id = msg![env; deps objectAtIndex:i];
            if dep != nil {
                let is_finished: bool = msg![env; dep isFinished];
                if !is_finished {
                    return false;
                }
            }
        }
    }

    true
}

- (bool)isExecuting {
    env.objc.borrow::<NSOperationHostObject>(this).state == OperationState::Executing
}

- (bool)isFinished {
    env.objc.borrow::<NSOperationHostObject>(this).state == OperationState::Finished
}

- (bool)isConcurrent {
    false // We don't support concurrent operations in HLE
}

- (bool)isAsynchronous {
    false // We don't support async operations in HLE
}

// MARK: - Dependencies

- (())addDependency:(id)op {
    if op == nil {
        return;
    }

    // Don't add dependency if already executing or finished
    let state = env.objc.borrow::<NSOperationHostObject>(this).state;
    if state != OperationState::Ready {
        log!("Warning: Attempting to add dependency to operation that is not ready");
        return;
    }

    let deps = env.objc.borrow::<NSOperationHostObject>(this).dependencies;

    let deps_arr = if deps == nil {
        let new_arr: id = msg_class![env; NSMutableArray alloc];
        let new_arr: id = msg![env; new_arr init];
        env.objc.borrow_mut::<NSOperationHostObject>(this).dependencies = new_arr;
        new_arr
    } else {
        deps
    };

    // Check if dependency already exists
    let contains: bool = msg![env; deps_arr containsObject:op];
    if !contains {
        let _: () = msg![env; deps_arr addObject:op];
    }
}

- (())removeDependency:(id)op {
    if op == nil {
        return;
    }
    let deps = env.objc.borrow::<NSOperationHostObject>(this).dependencies;
    if deps != nil {
        let _: () = msg![env; deps removeObject:op];
    }
}

- (id)dependencies {
    let deps = env.objc.borrow::<NSOperationHostObject>(this).dependencies;
    if deps == nil {
        msg_class![env; NSArray array]
    } else {
        let copy: id = msg![env; deps copy];
        autorelease(env, copy)
    }
}

// MARK: - Completion block

- (())setCompletionBlock:(id)block {
    let copy=blocks::copy(env,block.cast_const().cast()).cast_mut().cast();
    let old=std::mem::replace(&mut env.objc.borrow_mut::<NSOperationHostObject>(this).completion_block,copy);
    blocks::release_block(env,old.cast_const().cast());
}

- (id)completionBlock {
    let block = env.objc.borrow::<NSOperationHostObject>(this).completion_block;
    block // Already retained in our object
}

// MARK: - Properties

- (())setName:(id)name {
    retain(env,name);
    let old=std::mem::replace(&mut env.objc.borrow_mut::<NSOperationHostObject>(this).name,name);
    release(env,old);
}

- (id)name {
    env.objc.borrow::<NSOperationHostObject>(this).name
}

- (())setQueuePriority:(i32)priority {
    env.objc.borrow_mut::<NSOperationHostObject>(this).queue_priority = priority;
}

- (i32)queuePriority {
    env.objc.borrow::<NSOperationHostObject>(this).queue_priority
}

// MARK: - Waiting

- (())waitUntilFinished {
    loop {
        let finished:bool=msg![env;this isFinished];
        if finished {break;}
        scheduling::wait_tick(env);
    }
}

@end

@implementation NSInvocationOperation: NSOperation

// allocWithZone: and dealloc are now inherited from NSOperation

- (id)initWithTarget:(id)target selector:(SEL)sel object:(id)arg {
    let this: id = msg![env; this init];
    if this != nil {
        retain(env, target);
        if arg != nil {
            retain(env, arg);
        }

        let host_object = env.objc.borrow_mut::<NSOperationHostObject>(this);
        host_object.target = target;
        host_object.selector = Some(sel);
        host_object.arg = arg;
    }
    this
}

- (id)initWithInvocation:(id)invocation {
    let this: id = msg![env; this init];
    if this != nil && invocation != nil {
        retain(env, invocation);
        env.objc.borrow_mut::<NSOperationHostObject>(this).invocation = invocation;
    }
    this
}

- (())main {
    // Check for cancellation
    let cancelled = env.objc.borrow::<NSOperationHostObject>(this).cancelled;
    if cancelled {
        return;
    }

    let (target, sel_opt, arg, invocation) = {
        let host_object = env.objc.borrow::<NSOperationHostObject>(this);
        (
            host_object.target,
            host_object.selector,
            host_object.arg,
            host_object.invocation,
        )
    };

    if invocation != nil {
        () = msg![env; invocation invoke];
        return;
    }

    if target != nil {
        if let Some(sel) = sel_opt {
            let _:id=crate::objc::msg_send_no_type_checking(env,(target,sel,arg));
        }
    }
}

- (id)result {
    // Would need to store the result from the invocation
    nil
}

@end

@implementation NSBlockOperation: NSOperation

+ (id)blockOperationWithBlock:(id)block {
    let operation:id=msg![env;this alloc];let operation:id=msg![env;operation init];
    ()=msg![env;operation addExecutionBlock:block];
    autorelease(env,operation)
}
- (())addExecutionBlock:(id)block {
    assert!(env.objc.borrow::<NSOperationHostObject>(this).state==OperationState::Ready,
            "Cannot add an execution block after starting an NSBlockOperation");
    if block!=nil {
        let block=blocks::copy(env,block.cast_const().cast()).cast_mut().cast();
        env.objc.borrow_mut::<NSOperationHostObject>(this).execution_blocks.push(block);
    }
}
- (id)executionBlocks {
    let blocks=env.objc.borrow::<NSOperationHostObject>(this).execution_blocks.clone();
    let result:id=msg_class![env;NSMutableArray new];
    for block in blocks {()=msg![env;result addObject:block];}
    autorelease(env,result)
}
- (())main {
    let blocks=env.objc.borrow::<NSOperationHostObject>(this).execution_blocks.clone();
    for &block in &blocks {retain(env,block);}
    for block in blocks {blocks::invoke(env,block);release(env,block);}
}

@end

@implementation NSOperationQueue: NSObject

+ (id)allocWithZone:(NSZonePtr)_zone {
    let host_object = Box::new(NSOperationQueueHostObject::default());
    env.objc.alloc_object(this, host_object, &mut env.mem)
}

+ (id)mainQueue {scheduling::main_queue(env)}
+ (id)currentQueue {scheduling::current_queue(env)}

- (id)init {
    let operations: id = msg_class![env; NSMutableArray alloc];
    let operations: id = msg![env; operations init];
    env.objc.borrow_mut::<NSOperationQueueHostObject>(this).operations = operations;
    env.objc.borrow_mut::<NSOperationQueueHostObject>(this).max_concurrent_operations = -1; // Default: unlimited
    this
}

- (())dealloc {
    let (operations, name) = {
        let host_object = env.objc.borrow::<NSOperationQueueHostObject>(this);
        (host_object.operations, host_object.name)
    };

    release(env, operations);
    release(env, name);

    env.objc.dealloc_object(this, &mut env.mem)
}

// MARK: - Adding operations

- (())addOperation:(id)op {
    scheduling::enqueue(env,this,op);
}

- (())addOperations:(id)ops waitUntilFinished:(bool)wait {
    if ops == nil {
        return;
    }

    let count: usize = msg![env; ops count];
    for i in 0..count {
        let op: id = msg![env; ops objectAtIndex:i];
        () = msg![env; this addOperation:op];
    }

    if wait {
        () = msg![env; this waitUntilAllOperationsAreFinished];
    }
}

- (())addOperationWithBlock:(id)block {
    if block==nil {return;}
    let operation:id=msg_class![env;NSBlockOperation blockOperationWithBlock:block];
    ()=msg![env;this addOperation:operation];
}

// MARK: - Queue control

- (())setSuspended:(bool)suspended {
    env.objc.borrow_mut::<NSOperationQueueHostObject>(this).suspended=suspended;
    if !suspended {scheduling::ensure_worker(env,this);}
}

- (bool)isSuspended {
    env.objc.borrow::<NSOperationQueueHostObject>(this).suspended
}

- (())setMaxConcurrentOperationCount:(i32)count {
    assert!(count==-1 || count>0,"Invalid maximum concurrent operation count");
    env.objc.borrow_mut::<NSOperationQueueHostObject>(this).max_concurrent_operations = count;
}

- (i32)maxConcurrentOperationCount {
    env.objc.borrow::<NSOperationQueueHostObject>(this).max_concurrent_operations
}

// MARK: - Cancellation

- (())cancelAllOperations {
    let snapshot=scheduling::snapshot(env,this);
    for &op in &snapshot {()=msg![env;op cancel];}
    for op in snapshot {release(env,op);}
}

// MARK: - Waiting

- (())waitUntilAllOperationsAreFinished {
    loop {
        let count:usize=msg![env;this operationCount];
        if count==0 {break;}
        scheduling::wait_tick(env);
    }
}

// MARK: - Properties

- (id)operations {
    let operations = env.objc.borrow::<NSOperationQueueHostObject>(this).operations;
    let copy: id = msg![env; operations copy];
    autorelease(env, copy)
}

- (usize)operationCount {
    let operations = env.objc.borrow::<NSOperationQueueHostObject>(this).operations;
    msg![env; operations count]
}

- (())setName:(id)name {
    retain(env,name);
    let old=std::mem::replace(&mut env.objc.borrow_mut::<NSOperationQueueHostObject>(this).name,name);
    release(env,old);
}

- (id)name {
    env.objc.borrow::<NSOperationQueueHostObject>(this).name
}

// MARK: - Quality of service (stub)

- (())setQualityOfService:(i32)_qos {
    // Ignored in HLE
}

- (i32)qualityOfService {
    0 // NSQualityOfServiceDefault
}

@end

};
