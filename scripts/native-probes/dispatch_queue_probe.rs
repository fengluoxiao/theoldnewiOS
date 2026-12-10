//! Queue identity is scoped to a callback and survives guest-thread switches.
use crate::{
    dyld::HostFunction,
    mem::{Mem, MutPtr, MutVoidPtr, Ptr},
    Environment,
};
use std::{
    sync::atomic::{AtomicU32, Ordering::SeqCst},
    time::Duration,
};

static QUEUE_A: AtomicU32 = AtomicU32::new(0);
static QUEUE_B: AtomicU32 = AtomicU32::new(0);
static SEM: AtomicU32 = AtomicU32::new(0);
static INNER: AtomicU32 = AtomicU32::new(0);
static CHECKS: AtomicU32 = AtomicU32::new(0);
static KEY: AtomicU32 = AtomicU32::new(0);
fn call(env: &mut Environment, name: &str, words: &[u32]) -> u32 {
    let f = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, name)
        .unwrap();
    let sp = env.cpu.regs()[13];
    let stack = sp - 64;
    for (i, &word) in words.iter().enumerate() {
        if i < 4 {
            env.cpu.regs_mut()[i] = word;
        } else {
            let p: MutPtr<u32> = Ptr::from_bits(stack + (i as u32 - 4) * 4);
            env.mem.write(p, word);
        }
    }
    env.cpu.regs_mut()[13] = stack;
    f.call_without_pushing_stack_frame(env);
    let value = env.cpu.regs()[0];
    env.cpu.regs_mut()[13] = sp;
    value
}
fn current(env: &mut Environment) -> u32 {
    call(env, "_dispatch_get_current_queue", &[])
}
fn inner(env: &mut Environment, expected: MutVoidPtr) {
    assert_eq!(current(env), expected.to_bits());
    assert_eq!(
        call(env, "_dispatch_get_specific", &[KEY.load(SeqCst)]),
        expected.to_bits()
    );
    CHECKS.fetch_add(1, SeqCst);
}
fn block_inner(env: &mut Environment, block: MutVoidPtr) {
    let expected: u32 = env.mem.read(block.cast::<u32>() + 5);
    assert_eq!(current(env), expected);
    CHECKS.fetch_add(1, SeqCst);
}
fn worker_callback(env: &mut Environment, _context: MutVoidPtr) {
    assert_eq!(current(env), QUEUE_B.load(SeqCst));
    assert_eq!(
        call(env, "_dispatch_get_specific", &[KEY.load(SeqCst)]),
        QUEUE_B.load(SeqCst)
    );
    env.sleep(Duration::from_millis(30));
    assert_eq!(current(env), QUEUE_B.load(SeqCst));
    call(env, "_dispatch_semaphore_signal", &[SEM.load(SeqCst)]);
}
fn drained(_env: &mut Environment, _context: MutVoidPtr) {}
fn worker(env: &mut Environment, _context: MutVoidPtr) -> MutVoidPtr {
    assert_eq!(
        current(env),
        call(env, "_dispatch_get_global_queue", &[0, 0])
    );
    let host: HostFunction = &(worker_callback as fn(&mut Environment, MutVoidPtr));
    let entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_QueueWorkerCallback", host);
    call(
        env,
        "_dispatch_sync_f",
        &[QUEUE_B.load(SeqCst), 0, entry.addr_with_thumb_bit()],
    );
    assert_eq!(
        current(env),
        call(env, "_dispatch_get_global_queue", &[0, 0])
    );
    MutVoidPtr::null()
}
fn outer(env: &mut Environment, _context: MutVoidPtr) {
    let a = QUEUE_A.load(SeqCst);
    let b = QUEUE_B.load(SeqCst);
    assert_eq!(current(env), a);
    assert_eq!(call(env, "_dispatch_get_specific", &[KEY.load(SeqCst)]), a);
    call(env, "_dispatch_sync_f", &[b, b, INNER.load(SeqCst)]);
    assert_eq!(current(env), a);
    let host: HostFunction = &(worker as fn(&mut Environment, MutVoidPtr) -> MutVoidPtr);
    let entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_QueueWorker", host);
    env.new_thread(
        entry,
        MutVoidPtr::null(),
        Mem::SECONDARY_THREAD_DEFAULT_STACK_SIZE,
    );
    env.sleep(Duration::from_millis(5));
    assert_eq!(
        current(env),
        a,
        "other guest threads must not see or overwrite this queue stack"
    );
    assert_eq!(
        call(
            env,
            "_dispatch_semaphore_wait",
            &[SEM.load(SeqCst), u32::MAX, u32::MAX]
        ),
        0
    );
    assert_eq!(current(env), a);
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let main = call(env, "_dispatch_get_main_queue", &[]);
    assert_eq!(current(env), main);
    let label = env.mem.alloc_and_write_cstr(b"native.queue.identity");
    let a = call(env, "_dispatch_queue_create", &[label.to_bits(), 0]);
    let b = call(env, "_dispatch_queue_create", &[label.to_bits(), 0]);
    assert_ne!(a, b);
    QUEUE_A.store(a, SeqCst);
    QUEUE_B.store(b, SeqCst);
    KEY.store(label.to_bits(), SeqCst);
    for queue in [a, b] {
        call(
            env,
            "_dispatch_queue_set_specific",
            &[queue, label.to_bits(), queue, 0],
        );
    }
    SEM.store(call(env, "_dispatch_semaphore_create", &[0]), SeqCst);
    let host: HostFunction = &(inner as fn(&mut Environment, MutVoidPtr));
    let entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_QueueInner", host);
    INNER.store(entry.addr_with_thumb_bit(), SeqCst);
    let host: HostFunction = &(outer as fn(&mut Environment, MutVoidPtr));
    let outer_entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_QueueOuter", host);
    call(
        env,
        "_dispatch_sync_f",
        &[a, 0, outer_entry.addr_with_thumb_bit()],
    );
    assert_eq!(current(env), main);
    let host: HostFunction = &(block_inner as fn(&mut Environment, MutVoidPtr));
    let block_entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_QueueBlock", host);
    let descriptor = env.mem.alloc(8).cast::<u32>();
    env.mem.write(descriptor, 0u32);env.mem.write(descriptor + 1, 24u32);
    let global_class=env.objc.get_known_class("__NSGlobalBlock", &mut env.mem);
    let block = env.mem.alloc(24).cast::<u32>();
    for (i, value) in [global_class.to_bits(), 1 << 28, 0, block_entry.addr_with_thumb_bit(), descriptor.to_bits(), a]
        .into_iter()
        .enumerate()
    {
        env.mem.write(block + i as u32, value);
    }
    for name in [
        "_dispatch_sync",
        "_dispatch_async",
        "_dispatch_barrier_sync",
        "_dispatch_barrier_async",
    ] {
        call(env, name, &[a, block.to_bits()]);
        assert_eq!(current(env), main);
    }
    for name in [
        "_dispatch_sync_f",
        "_dispatch_async_f",
        "_dispatch_barrier_sync_f",
        "_dispatch_barrier_async_f",
    ] {
        call(env, name, &[a, a, entry.addr_with_thumb_bit()]);
        assert_eq!(current(env), main);
    }
    call(env, "_dispatch_apply", &[2, a, block.to_bits()]);
    call(
        env,
        "_dispatch_apply_f",
        &[2, a, a, entry.addr_with_thumb_bit()],
    );
    // Wait for previous asynchronous work on the serial queue before counting
    // or freeing the global block. Async need not execute before returning.
    let host: HostFunction = &(drained as fn(&mut Environment, MutVoidPtr));
    let drain=env.dyld.create_guest_function(&mut env.mem,"__CI_QueueDrain",host);
    call(env,"_dispatch_sync_f",&[a,0,drain.addr_with_thumb_bit()]);
    assert_eq!(CHECKS.load(SeqCst), 13);
    call(env, "_dispatch_release", &[SEM.load(SeqCst)]);
    env.mem.free(block.cast());
    env.mem.free(descriptor.cast());
    env.mem.free(label.cast());
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-DISPATCH-QUEUE-TEST] native iOS27 exported block/function/barrier/apply queue identity, nested restoration and isolated interleaved guest-thread contexts passed");
}
