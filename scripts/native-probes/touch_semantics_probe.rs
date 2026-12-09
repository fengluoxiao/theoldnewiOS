// CI-only: exercise the ordinary guest UIKit event and target/action paths.
static CI_TAPS: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static CI_SWIPES: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
pub(crate) fn ci_verify_touch_semantics(env: &mut Environment) {
    use crate::frameworks::core_graphics::CGSize;
    use std::sync::atomic::Ordering::SeqCst;
    CI_TAPS.store(0, SeqCst);
    CI_SWIPES.store(0, SeqCst);
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let rect = CGRect { origin: CGPoint { x:0.0,y:0.0 }, size:CGSize { width:320.0,height:480.0 } };
    let window: id = msg_class![env; UIWindow alloc];
    let window: id = msg![env; window initWithFrame:rect];
    () = msg![env; window setHidden:false];
    let parent: id = msg_class![env; UIView alloc];
    let parent: id = msg![env; parent initWithFrame:rect];
    () = msg![env; window addSubview:parent];
    let child: id = msg_class![env; UIView alloc];
    let child: id = msg![env; child initWithFrame:rect];
    () = msg![env; parent addSubview:child];
    let target: id = msg_class![env; OldNewIOSTouchProbe new];
    let tap_action = env.objc.register_host_selector("didTap".into(), &mut env.mem);
    let swipe_action = env.objc.register_host_selector("didSwipe".into(), &mut env.mem);
    let tap: id = msg_class![env; UITapGestureRecognizer alloc];
    let tap: id = msg![env; tap initWithTarget:target action:tap_action];
    let swipe: id = msg_class![env; UISwipeGestureRecognizer alloc];
    let swipe: id = msg![env; swipe initWithTarget:target action:swipe_action];
    () = msg![env; parent addGestureRecognizer:tap];
    () = msg![env; parent addGestureRecognizer:swipe];
    let finger = FingerId::Touch(0x7788);
    let down = |env: &mut Environment| {
        handle_event(env, Event::TouchesDown(HashMap::from([(finger, (80.0,100.0))])));
        let touch = env.framework_state.uikit.ui_touch.current_touches[&finger];
        assert_eq!(env.objc.borrow::<UITouchHostObject>(touch).view, child);
        retain(env,touch);
        touch
    };
    let touch = down(env);
    handle_event(env, Event::TouchesUp(HashMap::from([(finger,(83.0,102.0))])));
    let count: NSUInteger = msg![env; touch tapCount];
    assert_eq!(count,1);
    assert_eq!(CI_TAPS.load(SeqCst),1,"ancestor tap must receive child touch");
    release(env,touch);
    // Decorative siblings must let the underlying control receive touches;
    // an application's explicit opt-in must still make each overlay hittable.
    for class_name in ["UIImageView", "UILabel"] {
        let class = env.objc.get_known_class(class_name, &mut env.mem);
        let overlay:id = msg![env; class alloc];
        let overlay:id = msg![env; overlay initWithFrame:rect];
        () = msg![env; parent addSubview:overlay];
        let interactive:bool = msg![env; overlay isUserInteractionEnabled];
        assert!(!interactive,"decorative view default must match native UIKit");
        let point = CGPoint { x:80.0,y:100.0 };
        let hit:id = msg![env; window hitTest:point withEvent:nil];
        assert_eq!(hit,child,"decorative overlay must not intercept underlying view");
        () = msg![env; overlay setUserInteractionEnabled:true];
        let hit:id = msg![env; window hitTest:point withEvent:nil];
        assert_eq!(hit,overlay,"explicit interaction opt-in must still be honored");
        () = msg![env; overlay removeFromSuperview];
        release(env,overlay);
    }
    // A swipe still receives touchesEnded, but must not qualify as a tap.
    let touch = down(env);
    handle_event(env, Event::TouchesMove(HashMap::from([(finger,(180.0,100.0))])));
    handle_event(env, Event::TouchesUp(HashMap::from([(finger,(180.0,100.0))])));
    let count: NSUInteger = msg![env; touch tapCount];
    assert_eq!(count,0);
    assert_eq!(CI_TAPS.load(SeqCst),1);
    assert_eq!(CI_SWIPES.load(SeqCst),1);
    release(env,touch);
    // Moving out and returning to the starting point must remain disqualified.
    let touch = down(env);
    handle_event(env, Event::TouchesMove(HashMap::from([(finger,(180.0,100.0))])));
    handle_event(env, Event::TouchesUp(HashMap::from([(finger,(80.0,100.0))])));
    let count: NSUInteger = msg![env; touch tapCount];
    assert_eq!(count,0);
    assert_eq!(CI_TAPS.load(SeqCst),1);
    release(env,touch);
    // Platforms may coalesce all intermediate movement into the up event.
    let touch = down(env);
    handle_event(env, Event::TouchesUp(HashMap::from([(finger,(180.0,100.0))])));
    let count: NSUInteger = msg![env; touch tapCount];
    assert_eq!(count,0);
    assert_eq!(CI_TAPS.load(SeqCst),1);
    release(env,touch);
    let touch = down(env);
    handle_event(env, Event::TouchCancelled(finger));
    let count: NSUInteger = msg![env; touch tapCount];
    assert_eq!(count,0);
    assert_eq!(CI_TAPS.load(SeqCst),1);
    release(env,touch);
    () = msg![env; window setHidden:true];
    release(env,tap);release(env,swipe);release(env,target);
    release(env,child);release(env,parent);release(env,window);release(env,pool);
    eprintln!("[CI-TOUCH-SEMANTICS-TEST] native iOS27 child-to-ancestor tap/swipe dispatch, irreversible tap slop, release-only movement and cancellation passed");
}
