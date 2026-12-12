//! Actual UIKit launch dispatch through the same helper as UIApplicationMain.
use crate::{
    frameworks::core_graphics::CGRect,
    objc::{
        id, msg, msg_class, msg_super, nil, objc_classes, release, ClassExports, HostObject,
        NSZonePtr,
    },
    Environment,
};
#[derive(Default)]
struct Launch {
    calls: Vec<u8>,
    options: id,
    window: id,
}
impl HostObject for Launch {}
static LAYOUT_EVENTS: std::sync::Mutex<Vec<u8>> = std::sync::Mutex::new(Vec::new());
static APPEARANCE_EVENTS: std::sync::Mutex<Vec<u8>> = std::sync::Mutex::new(Vec::new());
static APPEARANCE_PARENT: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static APPEARANCE_CHILD: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static SUPPRESS_FORWARDING: std::sync::atomic::AtomicBool =
    std::sync::atomic::AtomicBool::new(false);
fn appearance_event(this: id, base: u8) {
    let child = this.to_bits() == APPEARANCE_CHILD.load(std::sync::atomic::Ordering::SeqCst);
    APPEARANCE_EVENTS
        .lock()
        .unwrap()
        .push(base + u8::from(child));
}
pub const CLASSES: ClassExports = objc_classes! {
(env, this, _cmd);
@implementation OldNewiOSAppearanceProbe:UIViewController
- (bool)shouldAutomaticallyForwardAppearanceMethods {
    this.to_bits()!=APPEARANCE_PARENT.load(std::sync::atomic::Ordering::SeqCst)||!SUPPRESS_FORWARDING.load(std::sync::atomic::Ordering::SeqCst)
}
- (())viewWillAppear:(bool)animated {appearance_event(this,1);()=msg_super![env;this viewWillAppear:animated];}
- (())viewDidAppear:(bool)animated {appearance_event(this,3);()=msg_super![env;this viewDidAppear:animated];}
- (())viewWillDisappear:(bool)animated {appearance_event(this,5);()=msg_super![env;this viewWillDisappear:animated];}
- (())viewDidDisappear:(bool)animated {appearance_event(this,7);()=msg_super![env;this viewDidDisappear:animated];}
@end
@implementation OldNewiOSLaunchProbe: NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {
    env.objc.alloc_object(this, Box::<Launch>::default(), &mut env.mem)
}
- (bool)application:(id)_application willFinishLaunchingWithOptions:(id)options {
    {
        let host=env.objc.borrow_mut::<Launch>(this);
        assert!(host.calls.is_empty());host.calls.push(1);host.options=options;
    }
    let screen:id=msg_class![env;UIScreen mainScreen];
    let frame:CGRect=msg![env;screen bounds];
    let window:id=msg_class![env;UIWindow alloc];
    let window:id=msg![env;window initWithFrame:frame];
    let controller:id=msg_class![env;UIViewController new];
    ()=msg![env;window setRootViewController:controller];
    release(env,controller);
    ()=msg![env;window makeKeyAndVisible];
    env.objc.borrow_mut::<Launch>(this).window=window;
    false
}
- (bool)application:(id)_application didFinishLaunchingWithOptions:(id)options {
    let window={
        let host=env.objc.borrow_mut::<Launch>(this);
        assert_eq!(host.calls,[1]);assert_eq!(host.options,options);
        host.calls.push(2);host.window
    };
    let root:id=msg![env;window rootViewController];assert_ne!(root,nil);
    let hidden:bool=msg![env;window isHidden];assert!(!hidden);
    true
}
- (())applicationDidFinishLaunching:(id)_application {
    panic!("legacy callback must not run when the modern callback is present");
}
- (())dealloc {
    let window=env.objc.borrow::<Launch>(this).window;
    ()=msg![env;window setHidden:true];
    release(env,window);env.objc.dealloc_object(this,&mut env.mem);
}
@end
@implementation OldNewiOSLegacyLaunchProbe: NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {
    env.objc.alloc_object(this, Box::<Launch>::default(), &mut env.mem)
}
- (())applicationDidFinishLaunching:(id)_application {
    env.objc.borrow_mut::<Launch>(this).calls.push(3);
}
@end
@implementation OldNewiOSModernLaunchProbe: NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {
    env.objc.alloc_object(this, Box::<Launch>::default(), &mut env.mem)
}
- (bool)application:(id)_application didFinishLaunchingWithOptions:(id)_options {
    env.objc.borrow_mut::<Launch>(this).calls.push(2);true
}
@end
@implementation OldNewiOSControllerRootProbe: UIView
- (())layoutSubviews {
    LAYOUT_EVENTS.lock().unwrap().push(2);
    ()=msg_super![env;this layoutSubviews];
}
@end
@implementation OldNewiOSLayoutControllerProbe: UIViewController
- (())viewWillLayoutSubviews {
    LAYOUT_EVENTS.lock().unwrap().push(1);
    let view:id=msg![env;this view];
    // UIKit permits reentrant layout requests; the active pass must not
    // recursively dispatch the same controller callbacks.
    ()=msg![env;view layoutIfNeeded];
}
- (())viewDidLayoutSubviews {
    LAYOUT_EVENTS.lock().unwrap().push(3);
    let view:id=msg![env;this view];
    let children:id=msg![env;view subviews];
    let child:id=msg![env;children objectAtIndex:0u32];
    let bounds:CGRect=msg![env;view bounds];
    ()=msg![env;child setFrame:bounds];
}
@end
};
pub(crate) fn run(env: &mut Environment) {
    use crate::frameworks::uikit::ui_application::oldnewios_launch::notify;
    let saved_key: id = msg_class![env;UIWindow keyWindow];
    let application: id = msg_class![env;UIApplication sharedApplication];
    let delegate: id = msg_class![env;OldNewiOSLaunchProbe new];
    assert!(!notify(env, application, delegate));
    assert_eq!(env.objc.borrow::<Launch>(delegate).calls, [1, 2]);
    let window = env.objc.borrow::<Launch>(delegate).window;
    let key: id = msg_class![env;UIWindow keyWindow];
    assert_eq!(key, window);
    release(env, delegate);
    if saved_key != nil {
        () = msg![env;saved_key makeKeyAndVisible];
    }
    let legacy: id = msg_class![env;OldNewiOSLegacyLaunchProbe new];
    assert!(notify(env, application, legacy));
    assert_eq!(env.objc.borrow::<Launch>(legacy).calls, [3]);
    release(env, legacy);
    let modern: id = msg_class![env;OldNewiOSModernLaunchProbe new];
    assert!(notify(env, application, modern));
    assert_eq!(env.objc.borrow::<Launch>(modern).calls, [2]);
    release(env, modern);
    verify_layout_callbacks(env);
    verify_appearance(env);
    crate::oldnewios_ci_collection_view::run(env);
    eprintln!("[CI-APPLICATION-LAUNCH] native iOS27 will/did callback order, shared options identity, false return continuing launch, window/root visibility and optional/legacy delegates passed");
}

fn verify_appearance(env: &mut Environment) {
    use std::sync::atomic::Ordering::SeqCst;
    extern "C" {
        fn oldnewios_ci_controller_appearance_oracle() -> u64;
    }
    let parent: id = msg_class![env;OldNewiOSAppearanceProbe new];
    let child: id = msg_class![env;OldNewiOSAppearanceProbe new];
    APPEARANCE_PARENT.store(parent.to_bits(), SeqCst);
    APPEARANCE_CHILD.store(child.to_bits(), SeqCst);
    SUPPRESS_FORWARDING.store(false, SeqCst);
    APPEARANCE_EVENTS.lock().unwrap().clear();
    let title: id = msg![env;parent title];
    assert_eq!(title, nil);
    () = msg![env;parent addChildViewController:child];
    let parent_view: id = msg![env;parent view];
    let child_view: id = msg![env;child view];
    () = msg![env;parent_view addSubview:child_view];
    () = msg![env;child didMoveToParentViewController:parent];
    let p: id = msg![env;child parentViewController];
    assert_eq!(p, parent);
    let snapshot: id = msg![env;parent childViewControllers];
    let count: u32 = msg![env;snapshot count];
    assert_eq!(count, 1);
    () = msg![env;parent beginAppearanceTransition:true animated:false];
    () = msg![env;parent endAppearanceTransition];
    () = msg![env;parent beginAppearanceTransition:false animated:true];
    () = msg![env;parent endAppearanceTransition];
    () = msg![env;parent beginAppearanceTransition:true animated:false];
    () = msg![env;parent beginAppearanceTransition:true animated:false];
    () = msg![env;parent endAppearanceTransition];
    () = msg![env;parent endAppearanceTransition];
    SUPPRESS_FORWARDING.store(true, SeqCst);
    () = msg![env;parent beginAppearanceTransition:false animated:false];
    () = msg![env;parent endAppearanceTransition];
    let events = APPEARANCE_EVENTS.lock().unwrap().clone();
    let packed = unsafe { oldnewios_ci_controller_appearance_oracle() };
    let count = (packed >> 56) as usize;
    assert!(
        count <= 14,
        "Native UIKit returned an unexpected number of callbacks"
    );
    let expected: Vec<u8> = (0..count)
        .map(|index| ((packed >> (index * 4)) & 15) as u8)
        .collect();
    assert_eq!(
        events, expected,
        "appearance callbacks differ from native UIKit: {events:?}"
    );
    () = msg![env;child removeFromParentViewController];
    let p: id = msg![env;child parentViewController];
    assert_eq!(p, nil);
    let current: id = msg![env;parent childViewControllers];
    let count: u32 = msg![env;current count];
    assert_eq!(count, 0);
    let original_count: u32 = msg![env;snapshot count];
    assert_eq!(original_count, 1);
    // Unmatched end calls must not fabricate another completion notification.
    let before = APPEARANCE_EVENTS.lock().unwrap().len();
    () = msg![env;parent endAppearanceTransition];
    assert_eq!(APPEARANCE_EVENTS.lock().unwrap().len(), before);
    release(env, parent);
    release(env, child);
    APPEARANCE_PARENT.store(0, SeqCst);
    APPEARANCE_CHILD.store(0, SeqCst);
    eprintln!("[CI-CONTROLLER-APPEARANCE] containment snapshots/parent links, nested appearance callbacks and opt-out match native iOS27 UIKit; absent title stays nil");
}

fn verify_layout_callbacks(env: &mut Environment) {
    use crate::frameworks::core_graphics::{CGPoint, CGSize};
    let controller: id = msg_class![env;OldNewiOSLayoutControllerProbe new];
    let root: id = msg_class![env;OldNewiOSControllerRootProbe alloc];
    let bounds = CGRect {
        origin: CGPoint { x: 0.0, y: 0.0 },
        size: CGSize {
            width: 210.0,
            height: 120.0,
        },
    };
    let root: id = msg![env;root initWithFrame:bounds];
    let child: id = msg_class![env;UIView new];
    () = msg![env;root addSubview:child];
    () = msg![env;controller setView:root];
    LAYOUT_EVENTS.lock().unwrap().clear();
    () = msg![env;root setNeedsLayout];
    () = msg![env;root layoutIfNeeded];
    assert_eq!(*LAYOUT_EVENTS.lock().unwrap(), [1, 2, 3]);
    let frame: CGRect = msg![env;child frame];
    assert_eq!(frame, bounds);
    () = msg![env;root layoutIfNeeded];
    assert_eq!(*LAYOUT_EVENTS.lock().unwrap(), [1, 2, 3]);
    let resized = CGRect {
        size: CGSize {
            width: 320.0,
            height: 480.0,
        },
        ..bounds
    };
    () = msg![env;root setFrame:resized];
    () = msg![env;root layoutIfNeeded];
    assert_eq!(*LAYOUT_EVENTS.lock().unwrap(), [1, 2, 3, 1, 2, 3]);
    let frame: CGRect = msg![env;child frame];
    assert_eq!(frame, resized);
    release(env, controller);
    release(env, root);
    release(env, child);
    eprintln!("[CI-CONTROLLER-LAYOUT] native iOS27 will/view/did ordering, reentrant suppression, clean-pass coalescing and zero-sized child recovery after resize passed");
}
