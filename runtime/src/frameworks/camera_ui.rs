/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! CameraUI's application entry translated to the shared UIKit capture path.
//! This provider is selected by API/install name, never application identity.
//! It supplies native photo UI and a guest photo preview, not every historical
//! CameraUI control or a system Photos-library implementation.
use crate::dyld::{export_c_func, FunctionExports, HostDylib};
use crate::frameworks::core_graphics::{CGPoint, CGRect, CGSize};
use crate::frameworks::foundation::ns_string;
use crate::mem::MutPtr;
use crate::objc::{
    id, impl_HostObject_with_superclass, msg, msg_class, msg_super, nil, objc_classes, release,
    retain, ClassExports, HostObject, NSZonePtr,
};
use crate::Environment;

fn CAMApplicationMain(env: &mut Environment, argc: i32, argv: MutPtr<MutPtr<u8>>) -> i32 {
    let principal = ns_string::get_static_str(env, "CAMApplication");
    let delegate = ns_string::get_static_str(env, "CAMApplicationDelegate");
    log!("[CAMERA-APPLICATION] starting the shared UIKit camera application lifecycle");
    super::uikit::ui_application::UIApplicationMain(env, argc, argv, principal, delegate);
    0
}
#[derive(Default)]
struct Delegate {
    window: id,
}
impl HostObject for Delegate {}
#[derive(Default)]
struct Root {
    superclass: super::uikit::ui_view_controller::UIViewControllerHostObject,
    picker: id,
    image_view: id,
    status: id,
    button: id,
    opened: bool,
}
impl_HostObject_with_superclass!(Root);
fn rect(x: f32, y: f32, width: f32, height: f32) -> CGRect {
    CGRect {
        origin: CGPoint { x, y },
        size: CGSize { width, height },
    }
}
fn status(env: &mut Environment, controller: id, text: &str) {
    let label = env.objc.borrow::<Root>(controller).status;
    let text = ns_string::from_rust_string(env, text.to_owned());
    () = msg![env;label setText:text];
    release(env, text);
}
const CLASSES: ClassExports = objc_classes! {
    (env, this, _cmd);
    @implementation CAMApplication: UIApplication
    @end
    @implementation CAMApplicationDelegate: NSObject
    + (id)allocWithZone:(NSZonePtr)_zone { env.objc.alloc_object(this,Box::<Delegate>::default(),&mut env.mem) }
    - (id)window { env.objc.borrow::<Delegate>(this).window }
    - (())setWindow:(id)window {
        retain(env,window);let old=std::mem::replace(&mut env.objc.borrow_mut::<Delegate>(this).window,window);release(env,old);
    }
    - (bool)application:(id)_application didFinishLaunchingWithOptions:(id)_options {
        let screen:id=msg_class![env;UIScreen mainScreen];let bounds:CGRect=msg![env;screen bounds];
        let window:id=msg_class![env;UIWindow alloc];let window:id=msg![env;window initWithFrame:bounds];
        let controller:id=msg_class![env;_OldNewiOSCameraRootController new];
        ()=msg![env;window setRootViewController:controller];
        ()=msg![env;this setWindow:window];
        ()=msg![env;window makeKeyAndVisible];
        release(env,controller);release(env,window);
        log!("[CAMERA-APPLICATION] window installed; physical capture uses shared UIImagePickerController");
        true
    }
    - (())dealloc {let window=env.objc.borrow::<Delegate>(this).window;release(env,window);env.objc.dealloc_object(this,&mut env.mem);}
    @end

    @implementation _OldNewiOSCameraRootController: UIViewController
    + (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Root>::default(),&mut env.mem)}
    - (())loadView {
        ()=msg_super![env;this loadView];
        let view:id=msg![env;this view];let white:id=msg_class![env;UIColor whiteColor];()=msg![env;view setBackgroundColor:white];
        let image:id=msg_class![env;UIImageView new];()=msg![env;image setContentMode:1i32];
        let label:id=msg_class![env;UILabel new];()=msg![env;label setTextAlignment:1i32];()=msg![env;label setNumberOfLines:0i32];
        let button:id=msg_class![env;UIButton buttonWithType:1i32];
        let title=ns_string::get_static_str(env,"Open Camera");()=msg![env;button setTitle:title forState:0u32];
        let action=env.objc.register_host_selector("openCamera:".into(),&mut env.mem);
        ()=msg![env;button addTarget:this action:action forControlEvents:(1u32<<6)];
        ()=msg![env;view addSubview:image];()=msg![env;view addSubview:label];()=msg![env;view addSubview:button];
        let host=env.objc.borrow_mut::<Root>(this);host.image_view=image;host.status=label;host.button=button;
        release(env,image);release(env,label);
        status(env,this,"Photo preview");
    }
    - (())viewDidLayoutSubviews {
        ()=msg_super![env;this viewDidLayoutSubviews];
        let view:id=msg![env;this view];let bounds:CGRect=msg![env;view bounds];
        let width=bounds.size.width.max(1.0);let height=bounds.size.height.max(1.0);
        let host=env.objc.borrow::<Root>(this);let (image,label,button)=(host.image_view,host.status,host.button);
        let image_frame=rect(8.0,8.0,(width-16.0).max(1.0),(height-112.0).max(1.0));
        let label_frame=rect(8.0,(height-100.0).max(0.0),(width-16.0).max(1.0),40.0);
        let button_frame=rect(8.0,(height-56.0).max(0.0),(width-16.0).max(1.0),44.0);
        ()=msg![env;image setFrame:image_frame];
        ()=msg![env;label setFrame:label_frame];
        ()=msg![env;button setFrame:button_frame];
    }
    - (())viewDidAppear:(bool)animated {
        ()=msg_super![env;this viewDidAppear:animated];
        if !env.objc.borrow::<Root>(this).opened {
            env.objc.borrow_mut::<Root>(this).opened=true;
            ()=msg![env;this openCamera:nil];
        }
    }
    - (())openCamera:(id)_sender {
        let available:bool=msg_class![env;UIImagePickerController isSourceTypeAvailable:1i32];
        if !available {status(env,this,"Camera is unavailable on this device.");log!("[CAMERA-APPLICATION] native camera source unavailable; no synthetic preview");return;}
        let presented:id=msg![env;this presentedViewController];if presented!=nil{return;}
        let picker:id=msg_class![env;UIImagePickerController new];
        ()=msg![env;picker setSourceType:1i32];()=msg![env;picker setDelegate:this];
        let old=std::mem::replace(&mut env.objc.borrow_mut::<Root>(this).picker,picker);release(env,old);
        ()=msg![env;this presentModalViewController:picker animated:false];
    }
    - (())imagePickerController:(id)_picker didFinishPickingMediaWithInfo:(id)info {
        let key=ns_string::get_static_str(env,"UIImagePickerControllerOriginalImage");
        let image:id=msg![env;info objectForKey:key];
        let image_view=env.objc.borrow::<Root>(this).image_view;
        ()=msg![env;image_view setImage:image];
        status(env,this,"Photo preview");
        ()=msg![env;this dismissModalViewControllerAnimated:false];
        log!("[CAMERA-APPLICATION] captured UIImage delivered to guest preview; no Photos-library save claimed");
    }
    - (())imagePickerControllerDidCancel:(id)_picker {
        ()=msg![env;this dismissModalViewControllerAnimated:false];status(env,this,"Camera closed.");
    }
    - (())dealloc {
        let picker=env.objc.borrow::<Root>(this).picker;
        ()=msg![env;picker setDelegate:nil];release(env,picker);
        msg_super![env;this dealloc]
    }
    @end
};
const FUNCTIONS: FunctionExports = &[export_c_func!(CAMApplicationMain(_, _))];
pub const DYLIB: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/CameraUI.framework/CameraUI",
    aliases: &[],
    class_exports: &[CLASSES],
    constant_exports: &[],
    function_exports: &[FUNCTIONS],
};
