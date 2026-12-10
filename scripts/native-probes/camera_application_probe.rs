// Shared CameraUI lifecycle on the native iOS27 host. Not an original Camera
// executable or physical-camera test; the simulator must report unavailable.
pub(crate) fn ci_verify_camera_application(env:&mut Environment) {
    let regs=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    let available:bool=msg_class![env;UIImagePickerController isSourceTypeAvailable:1i32];
    if available {
        eprintln!("[CI-CAMERA-APPLICATION-SKIP] skipped automatic launch on a host with physical camera capability; no consent UI opened");
        return;
    }
    let pool:id=msg_class![env;NSAutoreleasePool new];
    let app:id=msg_class![env;UIApplication sharedApplication];
    let selector="application:didFinishLaunchingWithOptions:";
    let before=env.objc.class_declaring_instance_method(selector);
    let delegate:id=msg_class![env;CAMApplicationDelegate new];
    assert_eq!(env.objc.class_declaring_instance_method(selector),before,
        "loading a framework delegate must not change guest application delegate discovery");
    let launched:bool=msg![env;delegate application:app didFinishLaunchingWithOptions:nil];assert!(launched);
    let window:id=msg![env;delegate window];assert_ne!(window,nil);
    let root:id=msg![env;window rootViewController];assert_ne!(root,nil);
    // Exercise ordinary UIKit appearance, then check the real native
    // unavailability reaches visible guest state rather than fake frames.
    ()=msg![env;root viewDidAppear:false];
    ()=msg![env;root viewDidLayoutSubviews];
    let host=env.objc.borrow::<Root>(root);let (label,button)=(host.status,host.button);
    let text:id=msg![env;label text];
    assert_eq!(ns_string::to_rust_string(env,text),"Camera is unavailable on this device.");
    let bounds:CGRect=msg![env;button bounds];assert!(bounds.size.width>0.0&&bounds.size.height>0.0);
    let view:id=msg![env;root view];retain(env,view);
    ()=msg![env;window setHidden:true];release(env,delegate);release(env,view);
    ()=msg![env;pool drain];env.cpu.regs_mut().copy_from_slice(&regs);env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-CAMERA-APPLICATION-TEST] native iOS27 guest CameraUI window/root lifecycle, BOOL launch return, native-unavailable message and capture control layout passed; original Camera app and physical capture untested");
}
