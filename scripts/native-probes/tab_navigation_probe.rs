//! Controller ownership and template pixels, independent of any application.
use crate::{
    frameworks::{
        core_graphics::cg_image::{self, CGImageRef, CGImageRelease},
        foundation::ns_string::get_static_str,
    },
    image::Image,
    objc::{id, msg, msg_class, nil, release},
    Environment,
};
pub(crate) fn run(env: &mut Environment) {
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
    release(env, nav);
    release(env, vc);
    release(env, pool);
    log!("[CI-TAB-NAVIGATION] persistent items, root forwarding, replacement ownership, alpha/scale/orientation passed");
}
