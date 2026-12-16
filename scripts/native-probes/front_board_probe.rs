// CI only: real scene values, ARM32 fields, assign delegate and queue lifetime.
pub(crate) fn ci_application_service(env:&mut Environment){
    let create=function(env,"_dispatch_queue_create");
    let label:ConstVoidPtr=env.mem.alloc_and_write_cstr(b"CIFrontBoardService").cast_const().cast();
    let queue:MutVoidPtr=create.call_from_host(env,(label,0i32));
    let queue:id=queue.cast();
    let before:u32=msg![env;queue retainCount];
    let object:id=msg_class![env;FBSUIApplicationSystemService alloc];
    let object:id=msg![env;object initWithQueue:queue];
    assert_ne!(object,nil,"Actual native window/scene connection required");
    let count:u32=msg![env;queue retainCount];assert_eq!(count,before+1);
    let stored:id=env.mem.read(ivar(object,4));assert_eq!(stored,queue);
    let delegate:id=msg_class![env;NSObject new];
    let before_delegate:u32=msg![env;delegate retainCount];
    ()=msg![env;object setDelegate:delegate];
    let actual:id=msg![env;object delegate];assert_eq!(actual,delegate);
    let stored:id=env.mem.read(ivar(object,8));assert_eq!(stored,delegate);
    let count:u32=msg![env;delegate retainCount];assert_eq!(count,before_delegate);
    // The original is assign, not zeroing weak: nil it before releasing.
    ()=msg![env;object setDelegate:nil];release(env,delegate);
    let snapshot=snapshot(env,object);
    #[cfg(target_os="ios")]
    {
        extern "C" {fn oldnewios_fb_ci_compare(window:u64,snapshot:*const native_scene::Snapshot)->u32;}
        let code=env.on_parent_stack_in_coroutine(move|window,_|unsafe{
            oldnewios_fb_ci_compare(window.native_uiwindow(),&snapshot)
        });
        assert_eq!(code,0,"Host snapshot differs from independent native UIKit values");
    }
    let orientation:i32=msg![env;object activeInterfaceOrientation];
    assert_eq!(orientation,snapshot.interface_orientation);
    let brightness:f32=msg![env;object currentBacklightLevel];
    assert!((brightness-snapshot.brightness).abs()<0.00001);
    // Invalid requests do not change user brightness or pretend to succeed.
    let connection=session(env,object);
    assert!(!native_scene::set_backlight(env,&connection,f32::NAN));
    assert!(!native_scene::set_backlight(env,&connection,-1.0));
    assert!(!native_scene::set_backlight(env,&connection,2.0));
    drop(connection);release(env,object);
    let count:u32=msg![env;queue retainCount];assert_eq!(count,before);
    release(env,queue);env.mem.free(label.cast_mut());
    eprintln!("[CI-FRONTBOARD-SERVICE-TEST] actual scene/orientation/bounds/state/background budget, ARM32 fields, assign delegate and owned queue passed; not original app launch");
}
