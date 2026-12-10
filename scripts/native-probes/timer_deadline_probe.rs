// Appended to NSRunLoop only in the native CI host.
static CI_SLOW_TIMER_CALLS: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
fn ci_timer_replace(env: &mut Environment, target: id, parent: id) {
    let list: id = msg![env; parent userInfo];
    () = msg![env; parent invalidate];
    let selector = env.objc.lookup_selector("childDidFire:").unwrap();
    let child: id = crate::objc::msg_class![env; NSTimer
        scheduledTimerWithTimeInterval:0.0008f64 target:target selector:selector
        userInfo:nil repeats:false];
    () = msg![env; list addObject:child];
}

pub(crate) fn ci_verify_timer_deadlines(env: &mut Environment) {
    let run_loop: id = crate::objc::msg_class![env; NSRunLoop currentRunLoop];
    let baseline = oldnewios_deadlines::next_timer_due(env, run_loop);
    let target: id = crate::objc::msg_class![env; OldNewiOSTimerDeadlineProbe new];
    let list: id = crate::objc::msg_class![env; NSMutableArray new];
    let selector = env.objc.lookup_selector("replaceTimer:").unwrap();
    let parent: id = crate::objc::msg_class![env; NSTimer
        scheduledTimerWithTimeInterval:0.0001f64 target:target selector:selector
        userInfo:list repeats:true];
    retain(env, parent);
    let past: id = crate::objc::msg_class![env; NSDate dateWithTimeIntervalSinceNow:(-1.0f64)];
    () = msg![env; parent setFireDate:past];
    // The current snapshot's timer cancels itself and adds a different timer.
    // The old returned deadline is None, but waiting must use the new timer.
    let stale = ns_timer::handle_timer(env, parent);
    assert_eq!(stale, None);
    let child: id = msg![env; list objectAtIndex:0u32];
    let deadline = ns_timer::next_fire_time(env, child).unwrap();
    assert_eq!(oldnewios_deadlines::next_timer_due(env, run_loop),
        Some(baseline.map_or(deadline, |other| other.min(deadline))));
    // Moving a timer earlier during a callback must also affect this wait.
    let future: id = crate::objc::msg_class![env; NSDate dateWithTimeIntervalSinceNow:5.0f64];
    () = msg![env; child setFireDate:future];
    let later = ns_timer::next_fire_time(env, child).unwrap();
    () = msg![env; child setFireDate:past];
    let earlier = ns_timer::next_fire_time(env, child).unwrap();
    assert!(earlier < later);
    assert_eq!(oldnewios_deadlines::next_timer_due(env, run_loop),
        Some(baseline.map_or(earlier, |other| other.min(earlier))));
    () = msg![env; child invalidate];
    assert_eq!(oldnewios_deadlines::next_timer_due(env, run_loop), baseline);
    release(env, parent); release(env, list); release(env, target);
    let target: id = crate::objc::msg_class![env; OldNewiOSTimerDeadlineProbe new];
    let selector=env.objc.lookup_selector("slowTimer:").unwrap();
    let timer:id=crate::objc::msg_class![env;NSTimer timerWithTimeInterval:0.05f64 target:target selector:selector userInfo:nil repeats:true];
    retain(env,timer);
    ()=msg![env;timer setFireDate:past];
    CI_SLOW_TIMER_CALLS.store(0,std::sync::atomic::Ordering::SeqCst);
    let next=ns_timer::handle_timer(env,timer).unwrap();
    assert!(next>std::time::Instant::now(),"slow repeating callback left an expired catch-up deadline");
    assert_eq!(CI_SLOW_TIMER_CALLS.load(std::sync::atomic::Ordering::SeqCst),1);
    ()=msg![env;timer invalidate];release(env,timer);release(env,target);
    eprintln!("[CI-TIMER-OVERRUN-TEST] native iOS27 slow repeating callback skips missed periods and leaves a future deadline passed");
    eprintln!("[CI-RUNLOOP-TIMER-TEST] native iOS27 callback-created short timer, earlier fire-date mutation and cancellation refresh the live wait deadline passed");
}
