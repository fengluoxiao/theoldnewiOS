// CI-only real native/guest callback boundary. No old Apple binaries/UI.
use crate::mem::SafeRead;
#[repr(C)]
#[derive(Clone,Copy)]
struct CITextData {bidi:ConstPtr<u8>,strings:u32,levels:u32,runs:u32}
unsafe impl SafeRead for CITextData {}
fn ci_text_string(env:&mut Environment,start:i32,length:i32,user:MutVoidPtr)->id{
    assert_eq!((start,length),(70000,3));
    let mut state:CITextData=env.mem.read(user.cast());state.strings+=1;env.mem.write(user.cast(),state);
    crate::frameworks::foundation::ns_string::from_rust_string(env,"A😀".into())
}
fn ci_text_bidi(env:&mut Environment,start:i32,length:i32,user:MutVoidPtr)->ConstPtr<u8>{
    assert_eq!((start,length),(70000,3));
    let mut state:CITextData=env.mem.read(user.cast());state.levels+=1;env.mem.write(user.cast(),state);state.bidi
}
fn ci_text_run(env:&mut Environment,run:id,index:i32,user:MutVoidPtr)->id{
    assert_eq!(index,123);assert!(require(env,run,RUN).is_some());
    let mut state:CITextData=env.mem.read(user.cast());state.runs+=1;env.mem.write(user.cast(),state);
    retain(env,run)
}
extern "C" {fn oldnewios_ci_mutable_callbacks(context:u64)->u32;}
pub(crate) fn ci_mutable_callbacks(env:&mut Environment){
    let levels:MutPtr<u8>=env.mem.alloc(3).cast();env.mem.bytes_at_mut(levels,3).copy_from_slice(&[0,1,2]);
    let user=env.mem.alloc_and_write(CITextData{bidi:levels.cast_const(),strings:0,levels:0,runs:0});
    let f:crate::dyld::HostFunction=&(ci_text_string as fn(&mut Environment,i32,i32,MutVoidPtr)->id);
    let string=env.dyld.create_guest_function(&mut env.mem,"CI original string callback",f);
    let f:crate::dyld::HostFunction=&(ci_text_bidi as fn(&mut Environment,i32,i32,MutVoidPtr)->ConstPtr<u8>);
    let bidi=env.dyld.create_guest_function(&mut env.mem,"CI original bidi callback",f);
    let f:crate::dyld::HostFunction=&(ci_text_run as fn(&mut Environment,id,i32,MutVoidPtr)->id);
    let copy=env.dyld.create_guest_function(&mut env.mem,"CI original run-copy callback",f);
    let context=context(env,string,bidi,copy,user.cast(),&[]);assert_ne!(context,nil);
    let handle=env.objc.require_host_object::<Context>(context).handle;
    let(result,copies)=transport::scoped(env,||unsafe{oldnewios_ci_mutable_callbacks(handle)});
    private_layout::keep_copies(env,&[context],copies);assert_eq!(result,31,"Native callback flags={:#x}",result);
    let state=env.mem.read(user);assert_eq!((state.strings,state.levels,state.runs),(2,2,1));
    release(env,context);env.mem.free(user.cast());env.mem.free(levels.cast());
    eprintln!("[CI-MUTABLE-TEXT-CALLBACKS] native UTF16/surrogates, CFIndex widening, bidi pointer lifetime, raw user context and +1 run callback passed");
}
