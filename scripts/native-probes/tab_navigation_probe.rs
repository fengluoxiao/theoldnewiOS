//! Controller ownership and template pixels, independent of any application.
use crate::{
    frameworks::{
        core_graphics::cg_image::{self, CGImageRef, CGImageRelease},
        core_graphics::{CGPoint, CGRect, CGSize},
        foundation::ns_string::get_static_str,
    },
    image::Image,
    objc::{id, msg, msg_class, nil, release, retain},
    Environment,
};
pub(crate) fn run(env: &mut Environment) {
    let title = get_static_str(env, "Not available");
    let message = get_static_str(env, "The resource could not be loaded.");
    let alert: id = msg_class![env;UIAlertController alertControllerWithTitle:nil message:nil preferredStyle:1i32];
    () = msg![env;alert setTitle:title];
    () = msg![env;alert setMessage:message];
    let saved_title: id = msg![env;alert title];
    let saved_message: id = msg![env;alert message];
    let title_ok: bool = msg![env;saved_title isEqualToString:title];
    let message_ok: bool = msg![env;saved_message isEqualToString:message];
    assert!(title_ok && message_ok);
    let button = get_static_str(env, "Close");
    let action: id = msg_class![env;UIAlertAction _actionWithTitle:button image:nil style:0i32 handler:nil shouldDismissHandler:nil];
    () = msg![env;alert addAction:action];
    let actions: id = msg![env;alert actions];
    let first: id = msg![env;actions objectAtIndex:0u32];
    assert_eq!(first,action);
    let detail=get_static_str(env,"Secondary label");
    let descriptive:id=msg_class![env;UIAlertAction _actionWithTitle:button descriptiveText:detail image:nil style:0i32 handler:nil shouldDismissHandler:nil];
    assert_ne!(descriptive,nil,"the descriptive action factory must create a real selectable action");
    let text:id=msg![env;descriptive _descriptiveText];let matches:bool=msg![env;text isEqualToString:detail];assert!(matches);
    ()=msg![env;alert addAction:descriptive];
    let actions:id=msg![env;alert actions];let count:u32=msg![env;actions count];assert_eq!(count,2);
    let one:id=msg_class![env;NSSet setWithObject:title];
    let two:id=msg_class![env;NSSet setWithObject:message];
    let combined:id=msg![env;one setByAddingObjectsFromSet:two];
    let count:u32=msg![env;combined count];assert_eq!(count,2);
    let overlap:bool=msg![env;one intersectsSet:two];assert!(!overlap);
    let overlap:bool=msg![env;combined intersectsSet:one];assert!(overlap);
    let copied:id=msg_class![env;NSSet setWithSet:combined];
    let count:u32=msg![env;copied count];assert_eq!(count,2,"setWithSet must copy the members");
    let decimal = get_static_str(env, " -4294967297;");
    let parsed: i64 = msg![env;decimal longLongValue];
    assert_eq!(parsed,-4294967297);
    eprintln!("[CI-DOCUMENT-UI] alert properties, document action, signed long long passed");
    // Compare the navigation-container contract with the actual iOS 27 UIKit.
    unsafe {
        use std::ffi::{c_char, c_void};
        #[link(name = "objc")]
        extern "C" {
            fn objc_getClass(name: *const c_char) -> *mut c_void;
            fn sel_registerName(name: *const c_char) -> *mut c_void;
            fn objc_msgSend();
        }
        let get: unsafe extern "C" fn(*mut c_void, *mut c_void) -> *mut c_void =
            std::mem::transmute(objc_msgSend as *const ());
        let set: unsafe extern "C" fn(*mut c_void, *mut c_void, *mut c_void) -> *mut c_void =
            std::mem::transmute(objc_msgSend as *const ());
        let root = get(
            objc_getClass(c"UIViewController".as_ptr()),
            sel_registerName(c"new".as_ptr()),
        );
        let item = get(root, sel_registerName(c"tabBarItem".as_ptr()));
        let nav = get(
            objc_getClass(c"UINavigationController".as_ptr()),
            sel_registerName(c"alloc".as_ptr()),
        );
        let nav = set(
            nav,
            sel_registerName(c"initWithRootViewController:".as_ptr()),
            root,
        );
        assert_ne!(
            get(nav, sel_registerName(c"tabBarItem".as_ptr())),
            item,
            "an unadorned root does not replace the container item"
        );
        get(nav, sel_registerName(c"release".as_ptr()));
        get(root, sel_registerName(c"release".as_ptr()));
    }
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let vc: id = msg_class![env;UIViewController new];
    let title = get_static_str(env, "Synthetic tab");
    () = msg![env;vc setTitle:title];
    let item: id = msg![env;vc tabBarItem];
    let again: id = msg![env;vc tabBarItem];
    assert_eq!(item, again);
    let text: id = msg![env;item title];
    assert_eq!(text, title);
    let nav: id = msg_class![env;UINavigationController alloc];
    let nav: id = msg![env;nav initWithRootViewController:vc];
    let own: id = msg![env;nav tabBarItem];
    assert_ne!(own, item);
    let container: id = msg![env;nav view];
    let rect = CGRect {
        origin: CGPoint::default(),
        size: CGSize {
            width: 375.0,
            height: 667.0,
        },
    };
    () = msg![env;container setFrame:rect];
    () = msg![env;vc setEdgesForExtendedLayout:0u32];
    () = msg![env;container setNeedsLayout];
    () = msg![env;container layoutIfNeeded];
    let bar: id = msg![env;nav navigationBar];
    let parent: id = msg![env;bar superview];
    assert_eq!(parent, container);
    let bounds: CGRect = msg![env;bar bounds];
    assert_eq!(
        bounds.size,
        CGSize {
            width: 375.0,
            height: 44.0
        }
    );
    let root: id = msg![env;vc view];
    let frame: CGRect = msg![env;root frame];
    assert_eq!({ frame.origin.y }, 44.0);
    let navigation_item: id = msg![env;vc navigationItem];
    let displayed: id = msg![env;bar topItem];
    assert_eq!(displayed, navigation_item);
    let custom: id = msg_class![env;UIView alloc];
    let custom: id = msg![env;custom initWithFrame:(CGRect{origin:CGPoint::default(),size:CGSize{width:100.0,height:24.0}})];
    () = msg![env;navigation_item setTitleView:custom];
    () = msg![env;container layoutIfNeeded];
    let parent: id = msg![env;custom superview];
    assert_eq!(parent, bar);
    let frame: CGRect = msg![env;custom frame];
    assert_eq!(
        frame.size,
        CGSize {
            width: 100.0,
            height: 24.0
        }
    );
    () = msg![env;nav setNavigationBarHidden:true];
    let frame: CGRect = msg![env;root frame];
    assert_eq!({ frame.origin.y }, 0.0);
    () = msg![env;nav setNavigationBarHidden:false];
    () = msg![env;navigation_item setTitleView:nil];
    () = msg![env;container layoutIfNeeded];
    let parent: id = msg![env;custom superview];
    assert_eq!(parent, nil);
    release(env, custom);
    let inherited: id = msg_class![env;UIButton buttonWithType:0i32];
    () = msg![env;container addSubview:inherited];
    let tint: id =
        msg_class![env;UIColor colorWithRed:0.8f32 green:0.1f32 blue:0.3f32 alpha:1.0f32];
    () = msg![env;container setTintColor:tint];
    let actual: id = msg![env;inherited tintColor];
    assert_eq!(actual, tint);
    let local: id = msg_class![env;UIColor greenColor];
    () = msg![env;inherited setTintColor:local];
    () = msg![env;container setTintColor:nil];
    let actual: id = msg![env;inherited tintColor];
    assert_eq!(actual, local);
    () = msg![env;inherited removeFromSuperview];
    let cg = cg_image::from_image(
        env,
        Image::from_pixel_vec(vec![20, 30, 40, 128, 0, 0, 0, 0], (2, 1)),
    );
    let image: id = msg_class![env;UIImage imageWithCGImage:cg scale:2.0f32 orientation:3i32];
    CGImageRelease(env, cg);
    () = msg![env;item setImage:image];
    let forwarded: id = msg![env;nav tabBarItem];
    assert_eq!(forwarded, item);
    let replacement: id = msg_class![env;UITabBarItem new];
    () = msg![env;replacement setImage:image];
    () = msg![env;nav setTabBarItem:replacement];
    release(env, replacement);
    () = msg![env;nav setTabBarItem:replacement]; // sole-owned self assignment
    let actual: id = msg![env;nav tabBarItem];
    assert_eq!(actual, replacement);
    () = msg![env;nav setTabBarItem:nil];
    let actual: id = msg![env;nav tabBarItem];
    assert_eq!(actual, item);
    let color: id =
        msg_class![env;UIColor colorWithRed:1.0f32 green:0.5f32 blue:0.0f32 alpha:0.5f32];
    let tinted: id = msg![env;image _flatImageWithColor:color];
    assert_ne!(tinted, nil);
    let scale: f32 = msg![env;tinted scale];
    assert_eq!(scale, 2.0);
    let orientation: i32 = msg![env;tinted imageOrientation];
    assert_eq!(orientation, 3);
    let output: CGImageRef = msg![env;tinted CGImage];
    assert_eq!(
        cg_image::borrow_image(&env.objc, output).pixels(),
        &[64, 32, 0, 64, 0, 0, 0, 0]
    );
    let source: CGImageRef = msg![env;image CGImage];
    assert_eq!(
        cg_image::borrow_image(&env.objc, source).pixels(),
        &[20, 30, 40, 128, 0, 0, 0, 0]
    );
    // Both public animated array setters must update real bar content and
    // survive an array supplied by the receiver's own unretained getter.
    let button:id=msg_class![env;UIBarButtonItem new];
    let no_action:crate::objc::SEL=msg![env;button action];
    assert!(no_action.is_null());
    ()=msg![env;button setTitle:title];
    ()=msg![env;button setTitle:message];
    let caption:id=msg![env;button label];
    let shown:id=msg![env;caption text];
    let matches:bool=msg![env;shown isEqualToString:message];
    assert!(matches);
    ()=msg![env;button setImage:image];
    ()=msg![env;button setImage:image];
    let hidden:bool=msg![env;caption isHidden];
    assert!(hidden);
    ()=msg![env;button setImage:nil];
    let hidden:bool=msg![env;caption isHidden];
    assert!(!hidden);
    let first:id=msg_class![env;UIView new];
    let second:id=msg_class![env;UIView new];
    let holder:id=msg_class![env;UIView new];
    ()=msg![env;holder addSubview:first];
    ()=msg![env;holder addSubview:second];
    let action=env.objc.lookup_selector("removeFromSuperview").unwrap();
    ()=msg![env;button setTarget:first];
    ()=msg![env;button setAction:action];
    ()=msg![env;button setTarget:second];
    ()=msg![env;button sendActionsForControlEvents:(1u32<<6)];
    let previous:id=msg![env;first superview];
    let current:id=msg![env;second superview];
    assert_eq!((previous,current),(holder,nil));
    ()=msg![env;button setAction:no_action];
    ()=msg![env;button setTarget:nil];
    release(env,first);
    release(env,second);
    release(env,holder);
    for left in [true,false] {
        retain(env,button);
        let list=crate::frameworks::foundation::ns_array::from_vec(env,vec![button]);
        if left{()=msg![env;navigation_item setLeftBarButtonItems:list animated:false];}
        else{()=msg![env;navigation_item setRightBarButtonItems:list animated:false];}
        release(env,list);
        let held:id=if left{msg![env;navigation_item leftBarButtonItems]}else{msg![env;navigation_item rightBarButtonItems]};
        if left{()=msg![env;navigation_item setLeftBarButtonItems:held animated:false];()=msg![env;navigation_item setLeftBarButtonItems:nil animated:false];}
        else{()=msg![env;navigation_item setRightBarButtonItems:held animated:false];()=msg![env;navigation_item setRightBarButtonItems:nil animated:false];}
        let single:id=if left{msg![env;navigation_item leftBarButtonItem]}else{msg![env;navigation_item rightBarButtonItem]};assert_eq!(single,nil);
    }
    release(env,button);
    // Guides stay stable, describe the real bar in child coordinates, and
    // retain a full 16-byte inset adjustment through the normal method ABI.
    ()=msg![env;vc setEdgesForExtendedLayout:15u32];()=msg![env;nav setNavigationBarHidden:false];
    ()=msg![env;container setNeedsLayout];()=msg![env;container layoutIfNeeded];
    let top:id=msg![env;vc topLayoutGuide];let again:id=msg![env;vc topLayoutGuide];assert_eq!(top,again);
    let length:f32=msg![env;top length];assert_eq!(length,44.0);
    let bottom:id=msg![env;vc bottomLayoutGuide];let length:f32=msg![env;bottom length];assert_eq!(length,0.0);
    ()=msg![env;nav setNavigationBarHidden:true];
    let top:id=msg![env;vc topLayoutGuide];let length:f32=msg![env;top length];assert_eq!(length,0.0);
    use crate::frameworks::uikit::ui_geometry::UIEdgeInsets;
    let inset=UIEdgeInsets{top:5.0,left:2.0,bottom:7.0,right:4.0};
    ()=msg![env;vc _setNavigationControllerContentInsetAdjustment:inset];
    let actual:UIEdgeInsets=msg![env;vc _navigationControllerContentInsetAdjustment];assert_eq!(actual,inset);
    let top:id=msg![env;vc topLayoutGuide];let length:f32=msg![env;top length];assert_eq!(length,5.0);
    let bottom:id=msg![env;vc bottomLayoutGuide];let length:f32=msg![env;bottom length];assert_eq!(length,7.0);
    release(env, nav);
    release(env, vc);
    release(env, pool);
    log!("[CI-TAB-NAVIGATION] persistent items, real navigation bar hierarchy, custom title views, bar hiding/content layout, inherited/local control tint, root forwarding, replacement ownership, alpha/scale/orientation passed");
}
