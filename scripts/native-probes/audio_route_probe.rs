// CI-only: compare translated guest dictionaries to actual AVAudioSession data.
pub(crate) fn ci_verify_audio_route(env: &mut Environment) {
    use crate::objc::{id, msg, nil, release};
    use crate::frameworks::foundation::{ns_string, NSUInteger};
    let snapshot = oldnewios_route::snapshot().expect("native AVAudioSession snapshot");
    let size = env.mem.alloc_and_write(4u32);
    let out: MutPtr<u32> = env.mem.alloc(8).cast();
    env.mem.write(out,0x55u32);env.mem.write(out+1,0xa5a5a5a5u32);
    let property = fourcc(b"crar");
    assert_eq!(AudioSessionGetProperty(env,property,size,out.cast()),0);
    assert_eq!(env.mem.read(size),4);
    assert_eq!(env.mem.read(out+1),0xa5a5a5a5);
    let object = id::from_bits(env.mem.read(out));
    assert_ne!(object,nil);
    for name in ["RouteDetailedDescription_Inputs", "RouteDetailedDescription_Outputs"] {
        let expected = snapshot.as_dictionary().unwrap()[name].as_array().unwrap();
        let key = ns_string::get_static_str(env,name);
        let array:id = msg![env; object objectForKey:key];
        let count:NSUInteger = msg![env; array count];
        assert_eq!(count as usize,expected.len());
        for (index,port) in expected.iter().enumerate() {
            let entry:id = msg![env; array objectAtIndex:(index as NSUInteger)];
            let key=ns_string::get_static_str(env,"RouteDetailedDescription_PortType");
            let value:id = msg![env; entry objectForKey:key];
            assert_eq!(ns_string::to_rust_string(env,value),port.as_dictionary().unwrap()["RouteDetailedDescription_PortType"].as_string().unwrap());
        }
    }
    release(env,object);
    env.mem.write(size,3u32);
    env.mem.write(out,0x55u32);env.mem.write(out+1,0xa5a5a5a5u32);
    assert_eq!(AudioSessionGetProperty(env,property,size,out.cast()),kAudioSessionBadPropertySizeError);
    assert_eq!(env.mem.read(out),0x55u32);
    assert_eq!(env.mem.read(out+1),0xa5a5a5a5u32);
    env.mem.free(size.cast());env.mem.free(out.cast());
    eprintln!("[CI-AUDIO-ROUTE-TEST] native iOS27 actual AVAudioSession ports match owned ARM32 route dictionaries and undersized output preserves guards passed");
}
