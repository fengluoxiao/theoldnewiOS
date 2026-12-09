//! Verify NIB root/view outlet order and nested graph loading on iOS27.
use crate::Environment;
use crate::frameworks::core_graphics::{CGRect, CGPoint, CGSize};
use crate::frameworks::foundation::{NSUInteger, ns_string::get_static_str};
use crate::frameworks::uikit::ui_view::ui_window::oldnewios_nib_root as graph;
use crate::objc::{id, msg, msg_class, nil, release};

pub(crate) fn run(env: &mut Environment) {
    let bounds = CGRect { origin: CGPoint { x: 0., y: 0. }, size: CGSize { width: 32., height: 48. } };
    let window: id = msg_class![env; UIWindow alloc];
    let window: id = msg![env; window initWithFrame:bounds];
    let controller: id = msg_class![env; UIViewController new];
    let view: id = msg_class![env; UIView alloc];
    let view: id = msg![env; view initWithFrame:bounds];
    graph::begin(env);
    graph::begin(env);
    () = msg![env; window setRootViewController:controller];
    let actual: id = msg![env; window rootViewController];
    assert_eq!(actual, controller);
    let loaded: bool = msg![env; controller isViewLoaded];
    assert!(!loaded, "root outlet must not load an incomplete view graph");
    let key = get_static_str(env, "view");
    () = msg![env; controller setValue:view forKey:key];
    graph::finish(env);
    let children: id = msg![env; window subviews];
    let count: NSUInteger = msg![env; children count];
    assert_eq!(count, 0, "nested NIB completion must wait for outer connections");
    graph::finish(env);
    let children: id = msg![env; window subviews];
    let count: NSUInteger = msg![env; children count];
    assert_eq!(count, 1, "exactly the final connected root view must be installed");
    let installed: id = msg![env; children objectAtIndex:0u32];
    assert_eq!(installed, view);
    () = msg![env; window setHidden:false];
    let hit: id = msg![env; window hitTest:(CGPoint { x: 10., y: 10. }) withEvent:nil];
    assert_eq!(hit, view, "no placeholder may remain above the connected view");
    graph::begin(env);
    () = msg![env; window setRootViewController:controller];
    () = msg![env; window setRootViewController:nil];
    graph::finish(env);
    let children: id = msg![env; window subviews];
    let count: NSUInteger = msg![env; children count];
    assert_eq!(count, 0, "a removed pending root must not be resurrected");
    release(env, view); release(env, controller); release(env, window);
    eprintln!("[CI-NIB-ROOT-TEST] native iOS27 root-before-view outlets, nested NIB completion, final view hit-testing and pending-root cancellation passed");
}
