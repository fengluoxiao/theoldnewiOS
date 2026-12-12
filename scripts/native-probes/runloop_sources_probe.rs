// Executed in the iOS27 process, on both the guest main and a guest worker.
use crate::dyld::HostFunction;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering::SeqCst};
static CI_SOURCE_ORDER: AtomicU32 = AtomicU32::new(0);
static CI_SOURCE_SCHEDULES: AtomicU32 = AtomicU32::new(0);
static CI_SOURCE_CANCELS: AtomicU32 = AtomicU32::new(0);
static CI_SOURCE_RELEASES: AtomicU32 = AtomicU32::new(0);
static CI_SOURCE_WORKER: AtomicBool = AtomicBool::new(false);
fn ci_source_perform(env: &mut Environment, info: MutVoidPtr) {
    let data = info.cast::<u32>();
    let count = env.mem.read(data + 1);
    env.mem.write(data + 1, count + 1);
    let ordinal = CI_SOURCE_ORDER.fetch_add(1, SeqCst);
    env.mem.write(data + 3, ordinal);
    assert_eq!(env.current_thread as u32, env.mem.read(data + 4));
    if env.mem.read(data + 2) != 0 {
        env.mem.write(data + 2, 0);
        let source = CFTypeRef::from_bits(env.mem.read(data));
        CFRunLoopSourceSignal(env, source);
    }
    let invalidate = env.mem.read(data + 5);
    if invalidate != 0 { CFRunLoopSourceInvalidate(env, CFTypeRef::from_bits(invalidate)); }
}
fn ci_source_schedule(env: &mut Environment, info: MutVoidPtr, _rl: CFRunLoopRef, _mode: CFRunLoopMode) {
    CI_SOURCE_SCHEDULES.fetch_add(1, SeqCst);
    let source = CFTypeRef::from_bits(env.mem.read(info.cast::<u32>()));
    if source != nil { CFRunLoopSourceSignal(env, source); }
}
fn ci_source_cancel(_env: &mut Environment, _info: MutVoidPtr, _rl: CFRunLoopRef, _mode: CFRunLoopMode) {
    CI_SOURCE_CANCELS.fetch_add(1, SeqCst);
}
fn ci_source_retain(_env: &mut Environment, info: MutVoidPtr) -> MutVoidPtr {
    // Verify CF stores the returned pointer, not the original pointer.
    (info.cast::<u32>() + 1).cast()
}
fn ci_source_release(_env: &mut Environment, _info: MutVoidPtr) {
    CI_SOURCE_RELEASES.fetch_add(1, SeqCst);
}
fn ci_sources_contract(env: &mut Environment) {
    let rl: CFRunLoopRef = msg_class![env; NSRunLoop currentRunLoop];
    let mode = ns_string::get_static_str(env, kCFRunLoopDefaultMode);
    let other = ns_string::get_static_str(env, "CIExtraSourceMode");
    let perform = env.dyld.create_guest_function(&mut env.mem, "ci_source_perform", &(ci_source_perform as fn(&mut Environment, _) -> _));
    let schedule = env.dyld.create_guest_function(&mut env.mem, "ci_source_schedule", &(ci_source_schedule as fn(&mut Environment, _, _, _) -> _));
    let cancel = env.dyld.create_guest_function(&mut env.mem, "ci_source_cancel", &(ci_source_cancel as fn(&mut Environment, _, _, _) -> _));
    let retain = env.dyld.create_guest_function(&mut env.mem, "ci_source_retain", &(ci_source_retain as fn(&mut Environment, _) -> _));
    let release = env.dyld.create_guest_function(&mut env.mem, "ci_source_release", &(ci_source_release as fn(&mut Environment, _) -> _));
    let mut sources = Vec::new();
    for order in [10, -10, 0] {
        let memory = env.mem.alloc(28).cast::<u32>();
        let info = memory + 1;
        for i in 0..6 { env.mem.write(info + i, 0u32); }
        env.mem.write(info + 4, env.current_thread as u32);
        let context = env.mem.alloc_and_write(CFRunLoopSourceContext {
            version: 0, info: memory.cast(), retain, release,
            copyDescription: GuestFunction::null_ptr(), equal: GuestFunction::null_ptr(),
            hash: GuestFunction::null_ptr(), schedule, cancel, perform,
        });
        let source = CFRunLoopSourceCreate(env, kCFAllocatorDefault, order, context);
        env.mem.free(context.cast());
        env.mem.write(info, source.to_bits());
        assert_eq!(env.objc.borrow::<CFRunLoopSourceHostObject>(source).info, info.cast());
        CFRunLoopAddSource(env, rl, source, mode);
        CFRunLoopAddSource(env, rl, source, mode);
        CFRunLoopAddSource(env, rl, source, other);
        assert!(CFRunLoopContainsSource(env, rl, source, mode));
        sources.push((source, memory, info));
    }
    let before = CI_SOURCE_ORDER.load(SeqCst);
    // Signal-before-run and repeated signals coalesce. The schedule callback
    // signals all sources; execution still requires the owning loop to run.
    for &(source, _, info) in &sources {
        CFRunLoopSourceSignal(env, source);
        assert_eq!(env.mem.read(info + 1), 0);
    }
    crate::frameworks::foundation::ns_run_loop::run_run_loop_single_iteration(env, rl);
    for (index, &(_, _, info)) in sources.iter().enumerate() {
        assert_eq!(env.mem.read(info + 1), 1);
        assert_eq!(env.mem.read(info + 3), before + [2, 0, 1][index]);
    }
    let (source, _, info) = sources[0];
    env.mem.write(info + 2, 1u32);
    CFRunLoopSourceSignal(env, source);
    crate::frameworks::foundation::ns_run_loop::run_run_loop_single_iteration(env, rl);
    assert_eq!(env.mem.read(info + 1), 2);
    crate::frameworks::foundation::ns_run_loop::run_run_loop_single_iteration(env, rl);
    assert_eq!(env.mem.read(info + 1), 3);
    // Removal from one mode retains the other mode registration.
    CFRunLoopRemoveSource(env, rl, source, mode);
    assert!(!CFRunLoopContainsSource(env, rl, source, mode));
    assert!(CFRunLoopContainsSource(env, rl, source, other));
    // Earlier callback invalidates a later source already in the snapshot.
    env.mem.write(sources[1].2 + 5, source.to_bits());
    CFRunLoopSourceSignal(env, source);
    CFRunLoopSourceSignal(env, sources[1].0);
    crate::frameworks::foundation::ns_run_loop::run_run_loop_single_iteration(env, rl);
    assert_eq!(env.mem.read(info + 1), 3);
    assert!(!CFRunLoopSourceIsValid(env, source));
    let released = CI_SOURCE_RELEASES.load(SeqCst);
    for (source, memory, _) in sources {
        CFRunLoopSourceInvalidate(env, source);
        assert!(!CFRunLoopContainsSource(env, rl, source, other));
        CFRelease(env, source);
        env.mem.free(memory.cast());
    }
    assert_eq!(CI_SOURCE_RELEASES.load(SeqCst), released + 3);
}
fn ci_sources_worker(env: &mut Environment, _context: MutVoidPtr) {
    assert_ne!(env.current_thread, 0);
    ci_sources_contract(env);
    CI_SOURCE_WORKER.store(true, SeqCst);
}
pub(crate) fn ci_runloop_sources(env: &mut Environment) {
    ci_sources_contract(env);
    let worker: HostFunction = &(ci_sources_worker as fn(&mut Environment, _) -> _);
    let worker = env.dyld.create_guest_function(&mut env.mem, "ci_sources_worker", worker);
    let queue = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, "_dispatch_get_global_queue").unwrap();
    let queue: MutVoidPtr = queue.call_from_host(env, (0i32, 0u32));
    let submit = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, "_dispatch_async_f").unwrap();
    let _: () = submit.call_from_host(env, (queue, MutVoidPtr::null(), worker));
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(10);
    while !CI_SOURCE_WORKER.load(SeqCst) {
        assert!(std::time::Instant::now() < deadline);
        crate::frameworks::foundation::ns_operation::pump(env);
        env.sleep(std::time::Duration::from_millis(1));
    }
    assert_eq!(CI_SOURCE_SCHEDULES.load(SeqCst), 12);
    assert_eq!(CI_SOURCE_CANCELS.load(SeqCst), 12);
    eprintln!("[CI-RUNLOOP-SOURCE-TEST] native iOS27 main and worker source delivery, signal coalescing, order, re-signal, callback invalidation, modes and context ownership passed");
}
