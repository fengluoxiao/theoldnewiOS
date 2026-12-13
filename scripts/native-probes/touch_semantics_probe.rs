// CI-only: exercise the ordinary guest UIKit event and target/action paths.
static CI_TAPS: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static CI_SWIPES: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static CI_CONTROL_UP: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static CI_CONTROL_CANCEL: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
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
    ci_verify_many_touches(env, window, child);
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
    // A swipe must not qualify as a tap.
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
    let control:id=msg_class![env; UIControl alloc];
    let control:id=msg![env; control initWithFrame:rect];
    ()=msg![env; parent addSubview:control];
    let up=env.objc.register_host_selector("didControlUp".into(),&mut env.mem);
    let cancel=env.objc.register_host_selector("didControlCancel".into(),&mut env.mem);
    ()=msg![env; control addTarget:target action:up forControlEvents:(1u32<<6)];
    ()=msg![env; control addTarget:target action:cancel forControlEvents:(1u32<<8)];
    CI_CONTROL_UP.store(0,SeqCst);CI_CONTROL_CANCEL.store(0,SeqCst);
    for (is_swipe, cancels, expected_up, expected_cancel) in [
        (false,true,0,1),(false,false,1,1),(true,true,1,2),(true,false,2,2)
    ] {
        ()=msg![env; tap setEnabled:(!is_swipe)];
        ()=msg![env; tap setCancelsTouchesInView:cancels];
        ()=msg![env; swipe setCancelsTouchesInView:cancels];
        handle_event(env,Event::TouchesDown(HashMap::from([(finger,(80.0,100.0))])));
        let touch=env.framework_state.uikit.ui_touch.current_touches[&finger];
        retain(env,touch);
        assert_eq!(env.objc.borrow::<UITouchHostObject>(touch).view,control);
        let tracking:bool=msg![env; control tracking];assert!(tracking);
        let x=if is_swipe {180.0} else {80.0};
        if is_swipe {handle_event(env,Event::TouchesMove(HashMap::from([(finger,(x,100.0))])));}
        handle_event(env,Event::TouchesUp(HashMap::from([(finger,(x,100.0))])));
        assert_eq!(CI_CONTROL_UP.load(SeqCst),expected_up,"gesture cancellation must precede button up-inside");
        assert_eq!(CI_CONTROL_CANCEL.load(SeqCst),expected_cancel);
        let tracking:bool=msg![env; control tracking];assert!(!tracking);
        let highlighted:bool=msg![env; control isHighlighted];assert!(!highlighted);
        let phase:UITouchPhase=msg![env; touch phase];
        assert_eq!(phase,if cancels {UITouchPhaseCancelled} else {UITouchPhaseEnded});
        let winner=if is_swipe {swipe} else {tap};
        let state:i32=msg![env; winner state];assert_eq!(state,3,"winner remains recognized after cancelling its view");
        release(env,touch);
    }
    handle_event(env,Event::TouchesDown(HashMap::from([(finger,(80.0,100.0))])));
    handle_event(env,Event::TouchCancelled(finger));
    assert_eq!(CI_CONTROL_CANCEL.load(SeqCst),3);
    assert_eq!(CI_CONTROL_UP.load(SeqCst),2);
    let tracking:bool=msg![env; control tracking];assert!(!tracking);
    ()=msg![env; control removeFromSuperview];release(env,control);
    eprintln!("[CI-CONTROL-CANCEL-TEST] native iOS27 recognized tap/swipe cancel control tracking before up-inside, explicit opt-out preserves clicks and native cancellation clears tracking passed");
    () = msg![env; window setHidden:true];
    release(env,tap);release(env,swipe);release(env,target);
    release(env,child);release(env,parent);release(env,window);release(env,pool);
    eprintln!("[CI-TOUCH-SEMANTICS-TEST] native iOS27 child-to-ancestor tap/swipe dispatch, irreversible tap slop, release-only movement and cancellation passed");
    ci_verify_list_interaction(env);
}

fn ci_verify_list_interaction(env:&mut Environment){
    use crate::{frameworks::core_graphics::CGSize,oldnewios_ci_table_contract::{LIST_SELECTED,LIST_DRAG_STARTED,LIST_DRAG_ENDED}};
    use std::sync::atomic::Ordering::SeqCst;
    LIST_SELECTED.store(0,SeqCst);LIST_DRAG_STARTED.store(0,SeqCst);LIST_DRAG_ENDED.store(0,SeqCst);
    let frame=CGRect{origin:CGPoint{x:0.0,y:0.0},size:CGSize{width:320.0,height:480.0}};
    let window:id=msg_class![env;UIWindow alloc];let window:id=msg![env;window initWithFrame:frame];()=msg![env;window setHidden:false];
    let source:id=msg_class![env;OldNewiOSListTouchSource new];
    let small=CGRect{size:CGSize{width:320.0,height:88.0},..frame};
    let table:id=msg_class![env;UITableView alloc];let table:id=msg![env;table initWithFrame:small style:0i32];
    let name=crate::frameworks::foundation::ns_string::get_static_str(env,"touch-cell");let class=env.objc.get_known_class("UITableViewCell",&mut env.mem);
    ()=msg![env;table registerClass:class forCellReuseIdentifier:name];()=msg![env;table setDataSource:source];()=msg![env;table setDelegate:source];
    ()=msg![env;window addSubview:table];()=msg![env;table layoutIfNeeded];
    let finger=FingerId::Touch(0x7712);
    handle_event(env,Event::TouchesDown(HashMap::from([(finger,(40.0,20.0))])));
    handle_event(env,Event::TouchesUp(HashMap::from([(finger,(40.0,20.0))])));
    assert_eq!(LIST_SELECTED.load(SeqCst),1);
    handle_event(env,Event::TouchesDown(HashMap::from([(finger,(40.0,70.0))])));
    handle_event(env,Event::TouchesMove(HashMap::from([(finger,(40.0,15.0))])));
    handle_event(env,Event::TouchesUp(HashMap::from([(finger,(40.0,15.0))])));
    assert_eq!(LIST_SELECTED.load(SeqCst),1,"a drag cannot select a row");
    assert_eq!((LIST_DRAG_STARTED.load(SeqCst),LIST_DRAG_ENDED.load(SeqCst)),(1,1));
    let offset:CGPoint=msg![env;table contentOffset];assert!(offset.y>0.0);
    ()=msg![env;window setHidden:true];release(env,table);release(env,source);release(env,window);
    eprintln!("[CI-LIST-TOUCH] ordinary child-to-table touches select rows, drag updates offset, begin/end delegate delivery and irreversible tap cancellation passed");
}

fn ci_verify_many_touches(env: &mut Environment, window: id, view: id) {
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let refs = env.objc.get_refcount(view);
    () = msg![env; view setMultipleTouchEnabled:true];
    // 32 is a synthetic stress sample, never a runtime cap or a claim that
    // a particular physical display supports 32 simultaneous fingers.
    let points: HashMap<_, _> = (0..32).map(|n| (FingerId::Touch(0x9000 + n), (30.0 + n as f32, 90.0))).collect();
    handle_event(env, Event::TouchesDown(points.clone()));
    let identities = env.framework_state.uikit.ui_touch.current_touches.clone();
    assert_eq!(identities.len(), 32);
    let unique: HashSet<_> = identities.values().copied().collect(); assert_eq!(unique.len(), 32);
    let set: id = msg_class![env; NSMutableSet new]; autorelease(env, set);
    for &touch in identities.values() { () = msg![env; set addObject:touch]; }
    let event = ui_event::new_event(env, set); autorelease(env, event);
    for enabled in [true, false] {
        () = msg![env; view setMultipleTouchEnabled:enabled];
        // The admission property may affect future fingers; querying an
        // existing event must not discard fingers that were already admitted.
        let all: id = msg![env; event allTouches];
        let selected: id = msg![env; event touchesForView:view];
        let in_window: id = msg![env; event touchesForWindow:window];
        for value in [all, selected, in_window] { let count: NSUInteger = msg![env; value count]; assert_eq!(count, 32); }
    }
    let moved: HashMap<_, _> = points.iter().map(|(&finger, &(x,y))| (finger,(x+10.0,y+5.0))).collect();
    handle_event(env, Event::TouchesMove(moved));
    assert_eq!(env.framework_state.uikit.ui_touch.current_touches, identities);
    for n in 0..16 { handle_event(env, Event::TouchCancelled(FingerId::Touch(0x9000+n))); }
    assert_eq!(env.framework_state.uikit.ui_touch.current_touches.len(), 16);
    let remaining = points.into_iter().filter(|(finger, _)| env.framework_state.uikit.ui_touch.current_touches.contains_key(finger)).collect();
    handle_event(env, Event::TouchesUp(remaining));
    assert!(env.framework_state.uikit.ui_touch.current_touches.is_empty());
    release(env, pool);
    assert_eq!(env.objc.get_refcount(view), refs, "event queries leaked touches/views");
    eprintln!("[CI-MULTITOUCH-TEST] native iOS27 synthetic32 distinct guest touches, all/view/window queries, property change, stable moves, partial cancellation and complete lifetime cleanup passed; physical host finger limit unmeasured");
}
