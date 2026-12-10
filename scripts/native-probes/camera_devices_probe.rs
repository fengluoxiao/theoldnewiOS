// Appended only to the CI prepared native_devices module.
pub(crate) fn ci_verify_devices(env:&mut Environment) {
    let saved_regs=*env.cpu.regs();let saved_cpsr=env.cpu.cpsr();
    extern "C" {
        fn oldnewios_ci_native_capture_count()->u32;
        fn oldnewios_ci_native_capture_authorization(audio:u32)->i32;
    }
    let pool:id=msg_class![env;NSAutoreleasePool new];
    eprintln!("[CI-CAMERA-DEVICES-BEGIN] native enumeration next");
    let devices:id=msg_class![env;AVCaptureDevice devices];
    let count:u32=msg![env;devices count];
    assert_eq!(count,unsafe {oldnewios_ci_native_capture_count()},"no synthesized devices when the native host has none");
    let values=snapshot().expect("actual iOS AVFoundation inventory");
    let records=values.as_array().unwrap();assert_eq!(records.len(),count as usize);
    eprintln!("[CI-CAMERA-DEVICES-INVENTORY] {} devices",count);
    for (index,value) in records.iter().enumerate() {
        let record=value.as_dictionary().unwrap();
        let device:id=msg![env;devices objectAtIndex:(index as u32)];
        let position:i32=msg![env;device position];
        let name:id=msg![env;device localizedName];
        let identifier:id=msg![env;device uniqueID];
        let flash:bool=msg![env;device hasFlash];let torch:bool=msg![env;device hasTorch];
        assert_eq!(position,record["position"].as_signed_integer().unwrap() as i32);
        for (value,key) in [(name,"name"),(identifier,"id")] {
            if let Some(expected)=record.get(key).and_then(Value::as_string) {
                assert_ne!(value,nil);assert_eq!(ns_string::to_rust_string(env,value),expected);
            } else {assert_eq!(value,nil,"native nil metadata must stay nil, not a generated camera ID");}
        }
        assert_eq!(flash,record["flash"].as_boolean().unwrap());assert_eq!(torch,record["torch"].as_boolean().unwrap());
    }
    for (media,audio) in [("vide",0u32),("soun",1u32)] {
        let media=ns_string::from_rust_string(env,media.to_owned());
        let status:i32=msg_class![env;AVCaptureDevice authorizationStatusForMediaType:media];
        assert_eq!(status,unsafe {oldnewios_ci_native_capture_authorization(audio)});
        assert!((0..=3).contains(&status));release(env,media);
    }
    ci_verify_permission_delivery(env);
    ()=msg![env;pool drain];
    env.cpu.regs_mut().copy_from_slice(&saved_regs);env.cpu.set_cpsr(saved_cpsr);
    eprintln!("[CI-CAMERA-DEVICES-TEST] actual iOS27 native capture-device count, owned ARM32 metadata and video/audio authorization statuses match; preview/photo and physical hardware remain untested");
}

static CI_CAMERA_CALLBACKS:std::sync::atomic::AtomicU32=std::sync::atomic::AtomicU32::new(0);
fn ci_camera_permission(env:&mut Environment,block:ConstVoidPtr,granted:bool) {
    assert_ne!(env.current_thread,0,"permission completion uses an actual guest worker");
    assert!(!granted,"the CI-only completed request contains a denied result");
    assert_eq!(env.mem.read(block.cast::<u32>()+5),0x12345678);
    CI_CAMERA_CALLBACKS.fetch_add(1,std::sync::atomic::Ordering::SeqCst);
}
fn ci_verify_permission_delivery(env:&mut Environment) {
    use std::sync::atomic::Ordering::SeqCst;
    CI_CAMERA_CALLBACKS.store(0,SeqCst);
    let class=env.objc.get_known_class("__NSStackBlock",&mut env.mem);
    let descriptor=env.mem.alloc(8).cast::<u32>();
    env.mem.write(descriptor,0u32);env.mem.write(descriptor+1,24u32);
    let function:crate::dyld::HostFunction=&(ci_camera_permission as fn(&mut Environment,ConstVoidPtr,bool));
    let function=env.dyld.create_guest_function(&mut env.mem,"__CICameraPermission",function);
    let literal=env.mem.alloc(24).cast::<u32>();
    for (i,value) in [class.to_bits(),0,0,function.addr_with_thumb_bit(),descriptor.to_bits(),0x12345678].into_iter().enumerate() {
        env.mem.write(literal+i as u32,value);
    }
    let block=crate::libc::blocks::copy(env,literal.cast_const().cast());
    env.mem.write(literal+5,0u32);
    env.framework_state.avfoundation.av_capture.native_devices.pending.push(Permission{token:0,block});
    pump(env);assert_eq!(CI_CAMERA_CALLBACKS.load(SeqCst),0,"not an inline native callback");
    let limit=std::time::Instant::now()+std::time::Duration::from_secs(5);
    while CI_CAMERA_CALLBACKS.load(SeqCst)==0 {
        assert!(std::time::Instant::now()<limit);
        crate::frameworks::foundation::ns_operation::pump(env);
        env.sleep(std::time::Duration::from_millis(1));
    }
    assert_eq!(CI_CAMERA_CALLBACKS.load(SeqCst),1);pump(env);
    env.mem.free(literal.cast());env.mem.free(descriptor.cast());
    eprintln!("[CI-CAMERA-PERMISSION-DELIVERY] CI-only denied result uses a copied ARM32 Block, independent captures and deferred guest worker exactly once; real consent UI untested");
}
