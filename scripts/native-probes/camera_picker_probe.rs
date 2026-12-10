// Appended only to the prepared native_picker module during native iOS27 CI.
#[derive(Default)]
struct CIPickerDelegate { photos: u32, cancels: u32, legacy: u32 }
impl HostObject for CIPickerDelegate {}
pub(crate) const CI_CLASSES: crate::objc::ClassExports = objc_classes! {
    (env, this, _cmd);
    @implementation _OldNewiOSCICameraDelegate: NSObject
    + (id)allocWithZone:(NSZonePtr)_zone { env.objc.alloc_object(this, Box::<CIPickerDelegate>::default(), &mut env.mem) }
    - (())imagePickerController:(id)_picker didFinishPickingMediaWithInfo:(id)info {
        assert_eq!(env.current_thread, 0);
        let key = ns_string::get_static_str(env, "UIImagePickerControllerOriginalImage");
        let image: id = msg![env; info objectForKey:key]; assert_ne!(image, nil);
        let orientation: i32 = msg![env; image imageOrientation]; assert_eq!(orientation, 2);
        let size: crate::frameworks::core_graphics::CGSize = msg![env; image size];
        assert_eq!((size.width,size.height),(2.0,3.0));
        let key=ns_string::get_static_str(env,"UIImagePickerControllerEditedImage");
        let edited: id=msg![env;info objectForKey:key]; assert_ne!(edited,nil);
        let key=ns_string::get_static_str(env,"UIImagePickerControllerMediaType");
        let media:id=msg![env;info objectForKey:key]; assert_eq!(ns_string::to_rust_string(env,media),"public.image");
        let key=ns_string::get_static_str(env,"UIImagePickerControllerCropRect");
        let crop:id=msg![env;info objectForKey:key]; let rect:crate::frameworks::core_graphics::CGRect=msg![env;crop CGRectValue];
        assert_eq!((rect.size.width,rect.size.height),(3.0,2.0));
        env.objc.borrow_mut::<CIPickerDelegate>(this).photos+=1;
    }
    - (())imagePickerControllerDidCancel:(id)_picker {
        assert_eq!(env.current_thread,0);env.objc.borrow_mut::<CIPickerDelegate>(this).cancels+=1;
    }
    @end
    @implementation _OldNewiOSCILegacyCameraDelegate: NSObject
    + (id)allocWithZone:(NSZonePtr)_zone { env.objc.alloc_object(this, Box::<CIPickerDelegate>::default(), &mut env.mem) }
    - (())imagePickerController:(id)_picker didFinishPickingImage:(id)image editingInfo:(id)info {
        assert_ne!(image,nil);assert_ne!(info,nil);env.objc.borrow_mut::<CIPickerDelegate>(this).legacy+=1;
    }
    @end
};
pub(crate) fn ci_verify_picker(env:&mut Environment) {
    let saved_regs=*env.cpu.regs();let saved_cpsr=env.cpu.cpsr();
    extern "C" {
        fn oldnewios_ci_camera_picker_event(length:*mut u32)->*mut std::ffi::c_void;
        fn oldnewios_ci_native_picker_capability(query:i32,device:i32)->i32;
    }
    let pool:id=msg_class![env;NSAutoreleasePool new];
    let picker:id=msg_class![env;UIImagePickerController new];
    let navigation=env.objc.get_known_class("UINavigationController",&mut env.mem);
    let inherited:bool=msg![env;picker isKindOfClass:navigation];assert!(inherited);
    let view:id=msg![env;picker view];assert_ne!(view,nil,"controller host object embeds its superclasses");
    for device in [0i32,1] {for query in 0i32..=3 {
        assert_eq!(capability(query,device),unsafe{oldnewios_ci_native_picker_capability(query,device)}!=0);
    }}
    assert!(!source_available(0));assert!(!capability(1,3));
    let media:id=msg![env;picker mediaTypes];let count:u32=msg![env;media count];assert_eq!(count,1);
    let delegate:id=msg_class![env;_OldNewiOSCICameraDelegate new];
    let before:u32=msg![env;delegate retainCount];()=msg![env;picker setDelegate:delegate];
    let after:u32=msg![env;delegate retainCount];assert_eq!(before,after,"assign delegate does not form a retain cycle");
    let mut length=0;let bytes=unsafe{oldnewios_ci_camera_picker_event(&mut length)};assert!(!bytes.is_null());
    let event=unsafe{Value::from_reader(std::io::Cursor::new(std::slice::from_raw_parts(bytes.cast::<u8>(),length as usize))).unwrap()};
    unsafe{oldnewios_camera_picker_free(bytes)};
    deliver(env,picker,event.clone());
    assert_eq!(env.objc.borrow::<CIPickerDelegate>(delegate).photos,1);
    let mut cancel=plist::Dictionary::new();cancel.insert("cancelled".into(),Value::Boolean(true));
    deliver(env,picker,Value::Dictionary(cancel));assert_eq!(env.objc.borrow::<CIPickerDelegate>(delegate).cancels,1);
    let legacy:id=msg_class![env;_OldNewiOSCILegacyCameraDelegate new];()=msg![env;picker setDelegate:legacy];
    deliver(env,picker,event);assert_eq!(env.objc.borrow::<CIPickerDelegate>(legacy).legacy,1);
    ()=msg![env;picker setDelegate:nil];
    let retained_view:u32=msg![env;view retainCount];retain(env,view);
    release(env,picker);let final_view:u32=msg![env;view retainCount];assert_eq!(retained_view,final_view,"picker superclass dealloc releases its view");
    release(env,view);release(env,legacy);release(env,delegate);()=msg![env;pool drain];
    env.cpu.regs_mut().copy_from_slice(&saved_regs);env.cpu.set_cpsr(saved_cpsr);
    eprintln!("[CI-CAMERA-PICKER-TEST] native iOS27 availability oracle, inherited controller layout, assign delegate, native PNG/orientation/crop transfer, modern/legacy/cancel callbacks and superclass cleanup passed; physical preview/photo untested");
}
