// Included only in the instrumented iOS27 host, never in a shipping IPA.
use std::sync::{Mutex, atomic::{AtomicU32, Ordering::SeqCst}};
static CI_LOOP_EVENTS: Mutex<Vec<u32>> = Mutex::new(Vec::new());
static CI_LOOP_RETAINS: AtomicU32 = AtomicU32::new(0);
static CI_LOOP_RELEASES: AtomicU32 = AtomicU32::new(0);
static CI_LOOP_TIMERS: AtomicU32 = AtomicU32::new(0);
fn ci_loop_retain(_env: &mut Environment, info: MutVoidPtr) -> MutVoidPtr {
    CI_LOOP_RETAINS.fetch_add(1, SeqCst); MutVoidPtr::from_bits(info.to_bits() + 4)
}
fn ci_loop_release(_env: &mut Environment, info: MutVoidPtr) {
    assert!(matches!(info.to_bits(), 0x104 | 0x204 | 0x304));
    CI_LOOP_RELEASES.fetch_add(1, SeqCst);
}
fn ci_loop_observer(env: &mut Environment, _observer: id, activity: u32, info: MutVoidPtr) {
    assert_eq!(activity, kCFRunLoopBeforeSources);
    let rl: id = msg_class![env; NSRunLoop currentRunLoop];
    let mode = copy_mode(env, rl);
    assert_eq!(ns_string::to_rust_string(env, mode), "ONReferenceMode");
    release(env, mode);
    CI_LOOP_EVENTS.lock().unwrap().push(if info.to_bits() == 0x104 { 1 } else { 2 });
}
fn ci_loop_source(_env: &mut Environment, _info: MutVoidPtr) { CI_LOOP_EVENTS.lock().unwrap().push(3); }
fn ci_loop_timer(_env: &mut Environment, _timer: id, info: MutVoidPtr) {
    assert_eq!(info.to_bits(), 0x304); CI_LOOP_TIMERS.fetch_add(1, SeqCst);
}
pub(crate) fn ci_runloop_lifecycle(env: &mut Environment) {
    CI_LOOP_EVENTS.lock().unwrap().clear();
    CI_LOOP_RETAINS.store(0, SeqCst);CI_LOOP_RELEASES.store(0, SeqCst);CI_LOOP_TIMERS.store(0, SeqCst);
    let rl: id = msg_class![env; NSRunLoop currentRunLoop];
    assert_eq!(copy_mode(env, rl), nil);
    let mode = ns_string::get_static_str(env, "ONReferenceMode");
    let other = ns_string::get_static_str(env, "ONUnrelatedMode");
    let retain_cb = env.dyld.create_guest_function(&mut env.mem, "ci_loop_retain", &(ci_loop_retain as fn(&mut Environment, _) -> _));
    let release_cb = env.dyld.create_guest_function(&mut env.mem, "ci_loop_release", &(ci_loop_release as fn(&mut Environment, _) -> _));
    let observer_cb = env.dyld.create_guest_function(&mut env.mem, "ci_loop_observer", &(ci_loop_observer as fn(&mut Environment, _, _, _) -> _));
    let source_cb = env.dyld.create_guest_function(&mut env.mem, "ci_loop_source", &(ci_loop_source as fn(&mut Environment, _) -> _));
    let timer_cb = env.dyld.create_guest_function(&mut env.mem, "ci_loop_timer", &(ci_loop_timer as fn(&mut Environment, _, _) -> _));
    let source_context = env.mem.alloc_and_write(CFRunLoopSourceContext {
        version: 0, info: MutVoidPtr::null(), retain: GuestFunction::null_ptr(), release: GuestFunction::null_ptr(),
        copyDescription: GuestFunction::null_ptr(), equal: GuestFunction::null_ptr(), hash: GuestFunction::null_ptr(),
        schedule: GuestFunction::null_ptr(), cancel: GuestFunction::null_ptr(), perform: source_cb,
    });
    let source = CFRunLoopSourceCreate(env, kCFAllocatorDefault, 0, source_context);
    env.mem.free(source_context.cast());
    CFRunLoopAddSource(env, rl, source, mode);
    let mut observers = Vec::new();
    for (info, repeats, order) in [(0x100, true, -10), (0x200, false, 10)] {
        let context = env.mem.alloc_and_write(CFRunLoopObserverContext {
            version: 0, info: MutVoidPtr::from_bits(info), retain: retain_cb, release: release_cb,
            copy_description: GuestFunction::null_ptr(),
        });
        let create = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, "_CFRunLoopObserverCreate").unwrap();
        let observer: id = create.call_from_host(env, (kCFAllocatorDefault, kCFRunLoopBeforeSources, repeats, order, observer_cb, context));
        env.mem.free(context.cast());
        CFRunLoopAddObserver(env, rl, observer, mode);observers.push(observer);
    }
    CFRunLoopSourceSignal(env, source);
    // Unrelated mode does not consume the signal or fire observers.
    CFRunLoopRunInMode(env, other, 0.0, true);
    assert!(CI_LOOP_EVENTS.lock().unwrap().is_empty());
    assert_eq!(CFRunLoopRunInMode(env, mode, 0.0, true), kCFRunLoopRunHandledSource);
    assert_eq!(*CI_LOOP_EVENTS.lock().unwrap(), [1, 2, 3]);
    assert!(!CFRunLoopObserverIsValid(env, observers[1]));
    assert_eq!(CI_LOOP_RELEASES.load(SeqCst), 1);
    let context = env.mem.alloc_and_write(super::super::cf_run_loop_timer::CFRunLoopTimerContext {
        version: 0, info: MutVoidPtr::from_bits(0x300), retain: retain_cb, release: release_cb,
        copy_description: GuestFunction::null_ptr(),
    });
    let now: f64 = msg_class![env; NSDate timeIntervalSinceReferenceDate];
    let create = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, "_CFRunLoopTimerCreate").unwrap();
    let timer: id = create.call_from_host(env, (kCFAllocatorDefault, now - 1.0, 0.0f64, 0u32, 0i32, timer_cb, context));
    env.mem.free(context.cast());
    CFRunLoopAddTimer(env, rl, timer, mode);
    assert!(CFRunLoopContainsTimer(env, rl, timer, mode));
    CFRunLoopRunInMode(env, other, 0.0, false);
    assert_eq!(CI_LOOP_TIMERS.load(SeqCst), 0);
    CFRunLoopRunInMode(env, mode, 0.0, false);
    assert_eq!(CI_LOOP_TIMERS.load(SeqCst), 1);
    assert!(!CFRunLoopTimerIsValid(env, timer));
    assert!(!CFRunLoopContainsTimer(env, rl, timer, mode));
    assert_eq!(CI_LOOP_RETAINS.load(SeqCst), 3);
    assert_eq!(CI_LOOP_RELEASES.load(SeqCst), 2);
    CFRelease(env, timer);
    // A nested invocation must only consume its own stop flag and mode.
    enter(env, rl, mode);enter(env, rl, other);stop(env, rl);
    assert!(stopped(env, rl));leave(env, rl);
    assert!(!stopped(env, rl));assert_eq!(current_name(env, rl).unwrap(), "ONReferenceMode");leave(env, rl);
    for observer in observers { CFRunLoopObserverInvalidate(env, observer);CFRelease(env, observer); }
    CFRunLoopSourceInvalidate(env, source);CFRelease(env, source);
    assert_eq!(CI_LOOP_RELEASES.load(SeqCst), 3);
    assert_eq!(copy_mode(env, rl), nil);
    eprintln!("[CI-RUNLOOP-LIFECYCLE-TEST] iOS27 interpreter CF callbacks: ordered observers, one-shot/context ownership, isolated modes, actual ARM32 timer/observer export ABI and nested stop state passed");
}
