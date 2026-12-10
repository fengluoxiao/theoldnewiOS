// Appended to CADisplayLink in the native CI host only.
pub(crate) fn ci_verify_timing(env: &mut crate::Environment) {
    let selector = env.objc.lookup_selector("description").unwrap();
    let link: id = msg_class![env; CADisplayLink displayLinkWithTarget:nil selector:selector];
    retain(env, link);
    let initial: f64 = msg![env;link timestamp];
    assert_eq!(initial, 0.0);
    () = msg![env;link setFrameInterval:2i32];
    let timer = env.objc.borrow::<CADisplayLinkHostObject>(link).ns_timer;
    let before = crate::frameworks::core_animation::CACurrentMediaTime(env);
    () = msg![env;timer fire];
    let first: f64 = msg![env;link timestamp];
    let target: f64 = msg![env;link targetTimestamp];
    let duration: f64 = msg![env;link duration];
    let after = crate::frameworks::core_animation::CACurrentMediaTime(env);
    assert!(
        before <= first && first <= after,
        "display link uses a different clock epoch"
    );
    assert!((duration - 1.0 / 60.0).abs() < 1e-12);
    assert!((target - first - 2.0 * duration).abs() < 1e-9);
    std::thread::sleep(std::time::Duration::from_millis(2));
    let second: f64 = msg![env;link timestamp];
    assert_eq!(first, second);
    () = msg![env;link setPaused:true];
    () = msg![env;timer fire];
    let paused: f64 = msg![env;link timestamp];
    assert_eq!(paused, first);
    () = msg![env;link setPaused:false];
    () = msg![env;timer fire];
    let resumed: f64 = msg![env;link timestamp];
    assert!(resumed > first);
    () = msg![env;link invalidate];
    release(env, link);
    eprintln!("[CI-DISPLAY-TIMING-TEST] native iOS27 stable per-callback monotonic timestamp, targetTimestamp, refresh duration independent of frameInterval, pause/resume passed");
}
