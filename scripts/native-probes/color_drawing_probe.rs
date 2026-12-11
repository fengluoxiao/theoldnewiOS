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
        let send_equal: unsafe extern "C" fn(*mut c_void, *mut c_void, *mut c_void) -> i8 =
            std::mem::transmute(objc_msgSend as *const ());
        let equal = sel_registerName(c"isEqual:".as_ptr());
        let view=send_object(objc_getClass(c"UIView".as_ptr()),sel_registerName(c"new".as_ptr()));
        let background=sel_registerName(c"backgroundColor".as_ptr());
        let set_background=sel_registerName(c"setBackgroundColor:".as_ptr());
        let send_set:unsafe extern "C" fn(*mut c_void,*mut c_void,*mut c_void)=
            std::mem::transmute(objc_msgSend as *const ());
        assert!(send_object(view,background).is_null());
        send_set(view,set_background,color);
        assert_ne!(send_equal(send_object(view,background),equal,color),0);
        send_set(view,set_background,std::ptr::null_mut());
        assert!(send_object(view,background).is_null());
        send_void(view,sel_registerName(c"release".as_ptr()));
        let red = send_object(class, sel_registerName(c"redColor".as_ptr()));
        let object = send_object(objc_getClass(c"NSObject".as_ptr()), sel_registerName(c"new".as_ptr()));
        for (other, expected) in [(std::ptr::null_mut(), false), (object, false), (color, true), (red, false)] {
            assert_eq!(send_equal(color, equal, other) != 0, expected);
        }
        send_void(object, sel_registerName(c"release".as_ptr()));
        for selector in [c"setFill", c"setStroke", c"set"] {
            send_void(color, sel_registerName(selector.as_ptr()));
        }
        assert!(UIGraphicsGetCurrentContext().is_null());
    }
    assert_eq!(ui_graphics::UIGraphicsGetCurrentContext(env), nil);
    let color: id = msg_class![env;UIColor blueColor];
    let view:id=msg_class![env;UIView new];
    let background:id=msg![env;view backgroundColor];assert_eq!(background,nil);
    for _ in 0..16 {
        ()=msg![env;view setBackgroundColor:color];
        let background:id=msg![env;view backgroundColor];assert_ne!(background,nil);
        let equal:bool=msg![env;background isEqual:color];assert!(equal);
        ()=msg![env;view setBackgroundColor:nil];
        let background:id=msg![env;view backgroundColor];assert_eq!(background,nil);
    }
    crate::objc::release(env,view);
    let red: id = msg_class![env;UIColor redColor];
    let blue_copy: id = msg_class![env;UIColor colorWithRed:0.0f32 green:0.0f32 blue:1.0f32 alpha:1.0f32];
    let object: id = msg_class![env;NSObject new];
    let string = crate::frameworks::foundation::ns_string::get_static_str(env, "not a color");
    for (other, expected) in [(nil, false), (object, false), (string, false), (color, true), (blue_copy, true), (red, false)] {
        let actual: bool = msg![env;color isEqual:other];
        assert_eq!(actual, expected, "UIColor equality argument {other:?}");
    }
    crate::objc::release(env, object);
    let copy:id=msg![env;blue_copy copy];
    let equal:bool=msg![env;copy isEqual:blue_copy];assert!(equal);
    crate::objc::release(env,copy);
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
    eprintln!("[CI-COLOR-DRAWING-TEST] native UIKit and guest agree on nil/non-color/same/different color equality; guest component equality and no-context drawing/state updates passed");
    crate::oldnewios_ci_application_launch::run(env);
}
