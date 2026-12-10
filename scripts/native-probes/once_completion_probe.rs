//! Competing real guest workers must not return before once initialization.
use crate::{abi::{CallFromHost, GuestFunction}, dyld::HostFunction, mem::{MutPtr, MutVoidPtr}, Environment};
use std::{sync::atomic::{AtomicU32, Ordering::SeqCst}, time::{Duration, Instant}};
static CONTROL: AtomicU32 = AtomicU32::new(0);
static KIND: AtomicU32 = AtomicU32::new(0);
static CALLBACK: AtomicU32 = AtomicU32::new(0);
static BLOCK: AtomicU32 = AtomicU32::new(0);
static CALLERS: AtomicU32 = AtomicU32::new(0);
static INITIALIZERS: AtomicU32 = AtomicU32::new(0);
static READY: AtomicU32 = AtomicU32::new(0);
static RETURNED: AtomicU32 = AtomicU32::new(0);
fn initializer(env: &mut Environment) {
    assert_eq!(INITIALIZERS.fetch_add(1, SeqCst), 0);
    let control = MutPtr::<u32>::from_bits(CONTROL.load(SeqCst));
    let done = if KIND.load(SeqCst) == 0 {control + 1} else {control};
    assert_ne!(env.mem.read(done), u32::MAX, "once published completion before running its callback");
    let deadline = Instant::now() + Duration::from_secs(10);
    while CALLERS.load(SeqCst) < 3 {
        assert!(Instant::now() < deadline); env.sleep(Duration::from_millis(1));
    }
    env.sleep(Duration::from_millis(10));
    assert_eq!(RETURNED.load(SeqCst), 0, "a competitor returned through an unfinished once");
    READY.store(1, SeqCst);
}
fn callback(env: &mut Environment, _argument: MutVoidPtr) { initializer(env); }
fn invoke(env: &mut Environment) {
    let control = MutPtr::<u32>::from_bits(CONTROL.load(SeqCst));
    let callback = GuestFunction::from_addr_with_thumb_bit(CALLBACK.load(SeqCst));
    let kind = KIND.load(SeqCst);
    let name = match kind {0 => "_pthread_once", 1 => "_dispatch_once_f", 2 => "_dispatch_once", _ => "_swift_once"};
    let once = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, name).unwrap();
    match kind {
        0 => {let result: i32 = once.call_from_host(env, (control, callback)); assert_eq!(result, 0);}
        1 => {let _: () = once.call_from_host(env, (control, MutVoidPtr::null(), callback));}
        2 => {let _: () = once.call_from_host(env, (control, MutVoidPtr::from_bits(BLOCK.load(SeqCst))));}
        _ => {let _: () = once.call_from_host(env, (control, callback, MutVoidPtr::null()));}
    }
    assert_eq!(READY.load(SeqCst), 1);
    let done = if kind == 0 {control + 1} else {control}; assert_eq!(env.mem.read(done), u32::MAX);
}
fn worker(env: &mut Environment, _argument: MutVoidPtr) {
    assert_ne!(env.current_thread, 0); CALLERS.fetch_add(1, SeqCst);
    invoke(env); RETURNED.fetch_add(1, SeqCst);
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs(); let cpsr = env.cpu.cpsr();
    verify_rejected_urls(env);
    let plain: HostFunction = &(initializer as fn(&mut Environment));
    let plain = env.dyld.create_guest_function(&mut env.mem, "__CI_OnceInitializer", plain);
    let argument: HostFunction = &(callback as fn(&mut Environment, MutVoidPtr));
    let argument = env.dyld.create_guest_function(&mut env.mem, "__CI_OnceContextInitializer", argument);
    let work: HostFunction = &(worker as fn(&mut Environment, MutVoidPtr));
    let work = env.dyld.create_guest_function(&mut env.mem, "__CI_OnceCompetitor", work);
    let submit = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, "_dispatch_async_f").unwrap();
    let block = env.mem.alloc(32).cast::<u32>();
    let class = env.objc.get_known_class("__NSGlobalBlock", &mut env.mem);
    for (index, value) in [class.to_bits(), 1 << 28, 0, argument.addr_with_thumb_bit(), block.to_bits() + 24, 0, 0, 20].into_iter().enumerate() {
        env.mem.write(block + index as u32, value);
    }
    BLOCK.store(block.to_bits(), SeqCst);
    // Reuse one actual control allocation between valid, completed lifetimes.
    // Completion is in guest storage, rather than a stale address-only set.
    let control = env.mem.alloc(8).cast::<u32>(); CONTROL.store(control.to_bits(), SeqCst);
    for kind in 0..4 {
        KIND.store(kind, SeqCst); CALLERS.store(0, SeqCst); INITIALIZERS.store(0, SeqCst);
        READY.store(0, SeqCst); RETURNED.store(0, SeqCst);
        env.mem.write(control, if kind == 0 {0x30b1bcbau32} else {0}); env.mem.write(control + 1, 0u32);
        CALLBACK.store(if kind == 0 {plain} else {argument}.addr_with_thumb_bit(), SeqCst);
        for _ in 0..3 {let _: () = submit.call_from_host(env, (MutVoidPtr::from_bits(3), MutVoidPtr::null(), work));}
        let deadline = Instant::now() + Duration::from_secs(10);
        while RETURNED.load(SeqCst) < 3 {assert!(Instant::now() < deadline); env.sleep(Duration::from_millis(1));}
        assert_eq!(INITIALIZERS.load(SeqCst), 1); invoke(env); assert_eq!(INITIALIZERS.load(SeqCst), 1);
    }
    env.mem.free(control.cast()); env.mem.free(block.cast());
    *env.cpu.regs_mut() = regs; env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-ONCE-COMPLETION-TEST] native iOS27 actual competing workers wait for pthread/dispatch/block/Swift once completion, observe initialized state, execute once and permit reinitialized control storage passed");
}

fn verify_rejected_urls(env: &mut Environment) {
    use crate::objc::{id, msg, msg_class, nil};
    let app: id = msg_class![env; UIApplication sharedApplication];
    let result: bool = msg![env; app openURL:nil]; assert!(!result);
    for value in ["relative/path", "oldnewios-unregistered-test:payload"] {
        let text = crate::frameworks::foundation::ns_string::from_rust_string(env, value.into());
        let url: id = msg_class![env; NSURL URLWithString:text];
        let result: bool = msg![env; app canOpenURL:url]; assert!(!result);
        let result: bool = msg![env; app openURL:url]; assert!(!result);
    }
    eprintln!("[CI-APPLICATION-URL-TEST] native iOS27 nil, relative and unavailable URLs return failure while guest execution continues; no external URL was launched");
}
