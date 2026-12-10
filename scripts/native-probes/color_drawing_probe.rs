//! Compare actual UIKit no-context color calls and guest fill/stroke state.
use crate::{
    frameworks::{
        core_graphics::{cg_bitmap_context, cg_color_space, cg_context},
        uikit::ui_graphics,
    },
    objc::{id, msg, msg_class, nil},
    Environment,
};
use std::ffi::{c_char, c_void};
#[link(name = "objc")]
extern "C" {
    fn objc_getClass(name: *const c_char) -> *mut c_void;
    fn sel_registerName(name: *const c_char) -> *mut c_void;
    fn objc_msgSend();
}
#[link(name = "UIKit", kind = "framework")]
extern "C" {
    fn UIGraphicsGetCurrentContext() -> *mut c_void;
}
pub(crate) fn run(env: &mut Environment) {
    unsafe {
        assert!(UIGraphicsGetCurrentContext().is_null());
        let class = objc_getClass(c"UIColor".as_ptr());
        assert!(!class.is_null());
        let send_object: unsafe extern "C" fn(*mut c_void, *mut c_void) -> *mut c_void =
            std::mem::transmute(objc_msgSend as *const ());
        let send_void: unsafe extern "C" fn(*mut c_void, *mut c_void) =
            std::mem::transmute(objc_msgSend as *const ());
        let color = send_object(class, sel_registerName(c"blueColor".as_ptr()));
        assert!(!color.is_null());
        for selector in [c"setFill", c"setStroke", c"set"] {
            send_void(color, sel_registerName(selector.as_ptr()));
        }
        assert!(UIGraphicsGetCurrentContext().is_null());
    }
    assert_eq!(ui_graphics::UIGraphicsGetCurrentContext(env), nil);
    let color: id = msg_class![env;UIColor blueColor];
    () = msg![env;color setFill];
    () = msg![env;color setStroke];
    () = msg![env;color set];
    assert_eq!(ui_graphics::UIGraphicsGetCurrentContext(env), nil);
    let space = cg_color_space::CGColorSpaceCreateDeviceRGB(env);
    let memory = env.mem.alloc(64);
    let context = cg_bitmap_context::CGBitmapContextCreate(env, memory, 4, 4, 8, 16, space, 0x4001);
    assert_ne!(context, nil);
    cg_context::CGContextSetRGBFillColor(env, context, 1., 0., 0., 1.);
    cg_context::CGContextSetRGBStrokeColor(env, context, 0., 1., 0., 1.);
    ui_graphics::UIGraphicsPushContext(env, context);
    () = msg![env;color set];
    assert_eq!(
        cg_context::ci_color_drawing_state(env, context),
        ((0., 0., 1., 1.), (0., 0., 1., 1.))
    );
    ui_graphics::UIGraphicsPopContext(env);
    assert_eq!(ui_graphics::UIGraphicsGetCurrentContext(env), nil);
    cg_context::CGContextRelease(env, context);
    cg_color_space::CGColorSpaceRelease(env, space);
    env.mem.free(memory);
    eprintln!("[CI-COLOR-DRAWING-TEST] actual iOS27 UIKit accepts set/setFill/setStroke without a current context; guest matches and set updates both fill/stroke without inventing a context");
}
