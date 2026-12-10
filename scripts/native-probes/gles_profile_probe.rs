// Native ES3 profile and per-context string identity checks.
pub(crate) fn ci_verify_native_profile(env: &mut Environment) {
    use crate::objc::{id, msg, msg_class, release};
    use std::collections::BTreeSet;
    fn bytes(env: &Environment, pointer: ConstPtr<u8>) -> Vec<u8> {
        assert!(!pointer.is_null());env.mem.cstr_at(pointer).to_vec()
    }
    let registers=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    let previous:id=msg_class![env;EAGLContext currentContext];
    let a:id=msg_class![env;EAGLContext alloc];let a:id=msg![env;a initWithAPI:2u32];
    let b:id=msg_class![env;EAGLContext alloc];let b:id=msg![env;b initWithAPI:3u32];
    let _:bool=msg_class![env;EAGLContext setCurrentContext:a];
    let es2=glGetString(env,0x1f02);assert!(bytes(env,es2).starts_with(b"OpenGL ES 2."));
    let _:bool=msg_class![env;EAGLContext setCurrentContext:b];
    let es3=glGetString(env,0x1f02);let glsl=glGetString(env,0x8b8c);
    assert!(bytes(env,es3).starts_with(b"OpenGL ES 3."));
    assert!(bytes(env,glsl).windows(4).any(|text|text==b"3.00"));
    let actual=with_ctx_and_mem(env,|g,_| unsafe {
        std::ffi::CStr::from_ptr(g.GetString(0x1f02).cast()).to_bytes().to_vec()
    });
    assert_eq!(bytes(env,es3),actual);
    let extension_string=glGetString(env,0x1f03);
    let extension_bytes=bytes(env,extension_string);
    let expected:BTreeSet<Vec<u8>>=extension_bytes.split(|&b|b==b' ').filter(|s|!s.is_empty()).map(|s|s.to_vec()).collect();
    let count=with_ctx_and_mem(env,|g,_| unsafe {let mut count=0;g.GetIntegerv(0x821d,&mut count);count});
    let mut indexed=BTreeSet::new();
    for index in 0..count as u32 {
        let pointer=glGetStringi(env,0x1f03,index);
        assert_eq!(pointer,glGetStringi(env,0x1f03,index));
        indexed.insert(bytes(env,pointer));
    }
    assert_eq!(indexed,expected);
    assert_eq!(glGetError(env),0);
    assert!(glGetStringi(env,0x1f03,u32::MAX).is_null());
    assert_eq!(glGetError(env),0x501,"invalid index must not collide with unindexed extension cache");
    let _:bool=msg_class![env;EAGLContext setCurrentContext:a];assert_eq!(glGetString(env,0x1f02),es2);
    let _:bool=msg_class![env;EAGLContext setCurrentContext:b];assert_eq!(glGetString(env,0x1f02),es3);
    let _:bool=msg_class![env;EAGLContext setCurrentContext:previous];release(env,a);release(env,b);
    *env.cpu.regs_mut()=registers;env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-GLES-PROFILE-TEST] native iOS27 ES3 version/GLSL, exact driver profile, matching indexed extensions, per-context stable pointers and invalid-index errors passed");
}
