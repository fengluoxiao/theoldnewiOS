//! Real ARM32-export calls and guest-coroutine producer/consumer ordering.
use crate::{
    abi::CallFromHost,
    dyld::HostFunction,
    mem::{Mem, MutVoidPtr},
    Environment,
};
use std::{
    sync::atomic::{AtomicU32, Ordering::SeqCst},
    time::{Duration, Instant},
};
static PRODUCED: AtomicU32 = AtomicU32::new(0);
fn call(env: &mut Environment, name: &str, words: &[u32]) -> u32 {
    let proc = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, name)
        .unwrap();
    for (i, word) in words.iter().enumerate() {
        env.cpu.regs_mut()[i] = *word;
    }
    proc.call_without_pushing_stack_frame(env);
    env.cpu.regs()[0]
}
fn wait(env: &mut Environment, sem: u32, timeout: u64) -> u32 {
    call(
        env,
        "_dispatch_semaphore_wait",
        // Darwin ARM32 aligns 64-bit arguments to four bytes: r1/r2 here.
        &[sem, timeout as u32, (timeout >> 32) as u32, 0xdeadbeef],
    )
}
fn deadline(env: &mut Environment, nanos: i64) -> u64 {
    let proc = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dispatch_time")
        .unwrap();
    proc.call_from_host(env, (0u64, nanos))
}
fn producer(env: &mut Environment, sem: MutVoidPtr) -> MutVoidPtr {
    env.sleep(Duration::from_millis(20));
    PRODUCED.fetch_add(1, SeqCst);
    let result = call(env, "_dispatch_semaphore_signal", &[sem.to_bits()]);
    assert_eq!(result, 1, "a waiting consumer was awakened");
    MutVoidPtr::null()
}
fn spawn(env: &mut Environment, sem: u32) {
    let worker: HostFunction = &(producer as fn(&mut Environment, MutVoidPtr) -> MutVoidPtr);
    let entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_SemaphoreProducer", worker);
    env.new_thread(
        entry,
        MutVoidPtr::from_bits(sem),
        Mem::SECONDARY_THREAD_DEFAULT_STACK_SIZE,
    );
}
pub fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    // Only r0 is an argument: poison r1 to catch the former i64 signature.
    let sem = call(env, "_dispatch_semaphore_create", &[0, 0xa5a55a5a]);
    assert_ne!(sem, 0);
    assert_ne!(wait(env, sem, 0), 0, "empty NOW wait must time out");
    assert_eq!(call(env, "_dispatch_semaphore_signal", &[sem]), 0);
    assert_eq!(wait(env, sem, 0), 0);
    assert_ne!(wait(env, sem, 0), 0, "one signal consumed exactly once");
    let before = PRODUCED.load(SeqCst);
    spawn(env, sem);
    assert_eq!(wait(env, sem, u64::MAX), 0);
    assert_eq!(
        PRODUCED.load(SeqCst),
        before + 1,
        "FOREVER returned only after producer wrote data"
    );
    assert_ne!(wait(env, sem, 0), 0);
    let limit = deadline(env, 20_000_000);
    let started = Instant::now();
    assert_ne!(wait(env, sem, limit), 0);
    assert!(
        started.elapsed() >= Duration::from_millis(15),
        "finite deadline not immediate"
    );
    let before = PRODUCED.load(SeqCst);
    spawn(env, sem);
    let limit = deadline(env, 1_000_000_000);
    assert_eq!(wait(env, sem, limit), 0);
    assert_eq!(PRODUCED.load(SeqCst), before + 1);
    call(env, "_dispatch_retain", &[sem]);
    call(env, "_dispatch_release", &[sem]);
    assert_eq!(call(env, "_dispatch_semaphore_signal", &[sem]), 0);
    assert_eq!(wait(env, sem, 0), 0);
    call(env, "_dispatch_release", &[sem]);
    assert_eq!(call(env, "_dispatch_semaphore_create", &[u32::MAX, 0]), 0);
    let many = call(env, "_dispatch_semaphore_create", &[2, 0x12345678]);
    assert_eq!(wait(env, many, 0), 0);
    assert_eq!(wait(env, many, 0), 0);
    assert_ne!(wait(env, many, 0), 0);
    call(env, "_dispatch_release", &[many]);
    let early = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dispatch_time")
        .unwrap();
    let past: u64 = early.call_from_host(env, (10u64, -20i64));
    assert_eq!(past, 1, "negative delta must not cast to FOREVER");
    let wall = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dispatch_walltime")
        .unwrap();
    let future: u64 = wall.call_from_host(env, (crate::mem::ConstVoidPtr::null(), 10_000_000i64));
    let empty = call(env, "_dispatch_semaphore_create", &[0, 0xa5a55a5a]);
    let started = Instant::now();
    assert_ne!(wait(env, empty, future), 0);
    assert!(started.elapsed() >= Duration::from_millis(5));
    call(env, "_dispatch_release", &[empty]);
    let past_wall: u64 = early.call_from_host(env, ((-10i64) as u64, -20i64));
    assert_eq!(
        past_wall, 1,
        "expired wall deadline must not become FOREVER"
    );
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-DISPATCH-SEMAPHORE-TEST] native iOS27 ARM32 long ABI, real producer ordering, NOW/FOREVER/finite waits, signal accounting and retain/release passed");
}
