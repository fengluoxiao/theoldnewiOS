//! Actual UIKit launch dispatch through the same helper as UIApplicationMain.
use crate::{
    frameworks::core_graphics::CGRect,
    objc::{id, msg, msg_class, nil, objc_classes, release, ClassExports, HostObject, NSZonePtr},
    Environment,
};
#[derive(Default)]
struct Launch {
    calls: Vec<u8>,
    options: id,
    window: id,
}
impl HostObject for Launch {}
pub const CLASSES: ClassExports = objc_classes! {
(env, this, _cmd);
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
};
pub(crate) fn run(env:&mut Environment) {
    use crate::frameworks::uikit::ui_application::oldnewios_launch::notify;
    let saved_key=env.framework_state.uikit.ui_view.ui_window.key_window;
    let application:id=msg_class![env;UIApplication sharedApplication];
    let delegate:id=msg_class![env;OldNewiOSLaunchProbe new];
    assert!(!notify(env,application,delegate));
    assert_eq!(env.objc.borrow::<Launch>(delegate).calls,[1,2]);
    let window=env.objc.borrow::<Launch>(delegate).window;
    let key:id=msg_class![env;UIWindow keyWindow];assert_eq!(key,window);
    release(env,delegate);
    env.framework_state.uikit.ui_view.ui_window.key_window=saved_key;
    let legacy:id=msg_class![env;OldNewiOSLegacyLaunchProbe new];
    assert!(notify(env,application,legacy));
    assert_eq!(env.objc.borrow::<Launch>(legacy).calls,[3]);release(env,legacy);
    let modern:id=msg_class![env;OldNewiOSModernLaunchProbe new];
    assert!(notify(env,application,modern));
    assert_eq!(env.objc.borrow::<Launch>(modern).calls,[2]);release(env,modern);
    eprintln!("[CI-APPLICATION-LAUNCH] native iOS27 will/did callback order, shared options identity, false return continuing launch, window/root visibility and optional/legacy delegates passed");
}
