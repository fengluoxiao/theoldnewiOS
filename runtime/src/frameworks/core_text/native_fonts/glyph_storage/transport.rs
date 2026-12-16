/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Synchronous CoreText callbacks re-enter the original glyph-interface
//! subclass. A native object never keeps a pointer to an Environment.
use super::*;
use crate::{mem::SafeRead,objc::{ObjC,release,retain}};
use std::{any::Any,ffi::c_void,panic::{catch_unwind,AssertUnwindSafe}};

#[repr(C)]
#[derive(Clone,Copy)]
struct Fields {
    count:i32,glyphs:MutPtr<u16>,advances:MutPtr<CGSize>,props:MutPtr<u32>,
    indexes:MutPtr<i32>,absorbed:MutPtr<i32>,
}
unsafe impl SafeRead for Fields {}
const _:()=assert!(std::mem::size_of::<Fields>()==24);
#[repr(C)]
struct Snapshot {
    count:i64,glyphs:*const u16,advances:*const f64,props:*const u32,
    indexes:*const i64,absorbed:*const i64,
}
#[repr(C)]
struct Message {opcode:u32,reserved:u32,index:i64,other:i64,x:f64,y:f64,result:u64,snapshot:Snapshot}
const _:()=assert!(std::mem::size_of::<Snapshot>()==48);
const _:()=assert!(std::mem::size_of::<Message>()==96);
extern "C" {
    fn oldnewios_ct_set_guest_thread(thread:u64);
    fn oldnewios_ct_glyph_call(operation:u32,handle:u64,guest:u32,
        callback:extern "C" fn(*mut c_void,u32,*mut Message)->i32,context:*mut c_void)->u64;
}
pub(crate) fn thread_switched(thread:usize){
    #[cfg(target_os="ios")]
    unsafe{oldnewios_ct_set_guest_thread(thread as u64);}
    #[cfg(not(target_os="ios"))]
    let _=thread;
}
pub(super) struct Storage {interface:id,handle:u64,copies:Vec<id>}
impl HostObject for Storage {}
impl Drop for Storage {
    fn drop(&mut self){
        // Environment teardown cannot re-enter guest code. Normal -dealloc
        // uses an active callback frame and clears this owned handle first.
        #[cfg(target_os="ios")]
        if self.handle!=0{unsafe{ffi::oldnewios_ct_release(self.handle);}}
    }
}
#[derive(Default)]
struct Arrays {
    glyphs:Option<Vec<u16>>,advances:Option<Vec<f64>>,props:Option<Vec<u32>>,
    indexes:Option<Vec<i64>>,absorbed:Option<Vec<i64>>,
}
struct Frame {env:*mut Environment,arrays:Arrays,copies:Vec<id>,panic:Option<Box<dyn Any+Send>>}
fn read<T:SafeRead>(env:&Environment,pointer:MutPtr<T>,count:u32)->Option<Vec<T>> {
    if pointer.is_null(){return None;}
    let mut values=Vec::new();values.try_reserve_exact(count as usize).expect("Glyph snapshot allocation failed");
    for i in 0..count{values.push(env.mem.read(pointer+i));}Some(values)
}
fn pointer<T>(values:&Option<Vec<T>>)->*const T {values.as_ref().map_or(std::ptr::null(),|v|v.as_ptr())}
fn snapshot(frame:&mut Frame,interface:id,message:&mut Message){
    let env=unsafe{&mut *frame.env};
    let class=env.objc.get_known_class("CTGlyphStorageInterface",&mut env.mem);
    assert!(env.objc.class_is_subclass_of(ObjC::read_isa(interface,&env.mem),class),"Invalid original glyph interface");
    let fields:Fields=env.mem.read((interface.cast::<u8>()+4).cast());
    let count=u32::try_from(fields.count).expect("Negative original glyph count");
    let glyphs=read(env,fields.glyphs,count);
    assert!(count==0||glyphs.is_some(),"Original nonempty glyph storage has no glyph array");
    frame.arrays=Arrays {
        glyphs,
        advances:read(env,fields.advances,count).map(|v|v.into_iter().flat_map(|s|[s.width as f64,s.height as f64]).collect()),
        props:read(env,fields.props,count),
        indexes:read(env,fields.indexes,count).map(|v|v.into_iter().map(i64::from).collect()),
        absorbed:read(env,fields.absorbed,count).map(|v|v.into_iter().map(i64::from).collect()),
    };
    let a=&frame.arrays;
    message.snapshot=Snapshot{count:count as i64,glyphs:pointer(&a.glyphs),advances:pointer(&a.advances),
        props:pointer(&a.props),indexes:pointer(&a.indexes),absorbed:pointer(&a.absorbed)};
}
fn word(value:i64)->i32{i32::try_from(value).expect("Native glyph index does not fit the original ABI")}
fn execute(frame:&mut Frame,interface:id,m:&mut Message){
    if m.opcode==0{snapshot(frame,interface,m);return;}
    let env=unsafe{&mut *frame.env};let index=word(m.index);
    match m.opcode {
        1=>{
            let range=CFRange{location:index,length:word(m.other)};
            let copy:MutVoidPtr=msg![env;interface createCopy:range];
            if copy.is_null(){m.result=0;return;}
            let owned:id=copy.cast();
            let handle=env.objc.require_host_object::<Storage>(owned).handle;
            assert_ne!(handle,0,"Copied glyph storage has no native owner");
            m.result=unsafe{ffi::oldnewios_ct_retain(handle)};
            // The receiving root storage holds the guest +1 returned by
            // createCopy until its native storage/copies are released.
            frame.copies.push(owned);
        },
        2=>{
            let out=env.mem.alloc_and_write(CGSize{width:m.x as f32,height:m.y as f32});
            ()=msg![env;interface getCustomAdvance:out forIndex:index];
            let value=env.mem.read(out);env.mem.free(out.cast());m.x=value.width as f64;m.y=value.height as f64;
        },
        3=>{let glyph=u16::try_from(m.other).expect("Invalid native glyph ID");()=msg![env;interface setGlyphID:glyph forIndex:index];},
        4=>{let advance=CGSize{width:m.x as f32,height:m.y as f32};()=msg![env;interface setAdvance:advance forIndex:index];},
        5=>{let props=u32::try_from(m.result).expect("Invalid native glyph properties");()=msg![env;interface setProps:props forIndex:index];},
        6=>{let count=word(m.other);()=msg![env;interface setAbsorbedCount:count forIndex:index];},
        7=>{let string_index=word(m.other);()=msg![env;interface setStringIndex:string_index forIndex:index];},
        8=>{let other=word(m.other);()=msg![env;interface swapGlyph:index withIndex:other];},
        9=>{let range=CFRange{location:word(m.other),length:i32::try_from(m.result).expect("Invalid native glyph range")};()=msg![env;interface moveGlyphsTo:index from:range];},
        10=>{let range=CFRange{location:index,length:word(m.other)};()=msg![env;interface insertGlyphs:range];},
        11=>{()=msg![env;interface initGlyphStack:index];},
        12=>{()=msg![env;interface pushGlyph:index];},
        13=>{()=msg![env;interface popGlyph:index];},
        14=>{()=msg![env;interface disposeGlyphStack];},
        _=>panic!("Unknown CoreText glyph callback {}",m.opcode),
    }
}
extern "C" fn callback(context:*mut c_void,interface:u32,message:*mut Message)->i32 {
    if context.is_null()||message.is_null(){return 0;}
    let frame=unsafe{&mut *context.cast::<Frame>()};
    if frame.panic.is_some(){return 0;}
    match catch_unwind(AssertUnwindSafe(||execute(frame,id::from_bits(interface),unsafe{&mut *message}))) {
        Ok(())=>1,Err(error)=>{frame.panic=Some(error);0},
    }
}
fn call(env:&mut Environment,operation:u32,handle:u64,interface:id)->(u64,Vec<id>) {
    assert!(cfg!(target_os="ios"),"Glyph transport requires a native iOS27 host");
    thread_switched(env.current_thread);
    let mut frame=Frame{env,arrays:Arrays::default(),copies:Vec::new(),panic:None};
    let result=unsafe{oldnewios_ct_glyph_call(operation,handle,interface.to_bits(),callback,
        (&mut frame as *mut Frame).cast())};
    if let Some(error)=frame.panic{std::panic::resume_unwind(error);}
    (result,frame.copies)
}
pub(super) fn create(env:&mut Environment,interface:id)->id {
    if interface==nil||!cfg!(target_os="ios"){return nil;}
    retain(env,interface);
    let (handle,copies)=call(env,0,0,interface);
    if handle==0 {for copy in copies{release(env,copy);}release(env,interface);log!("[CORETEXT] native glyph storage creation failed");return nil;}
    let class=env.objc.get_known_class("_OldNewiOSCTGlyphStorage",&mut env.mem);
    env.objc.alloc_object(class,Box::new(Storage{interface,handle,copies}),&mut env.mem)
}
pub(super) fn interface(env:&Environment,value:id)->id {env.objc.require_host_object::<Storage>(value).interface}
pub(super) fn sync(env:&mut Environment,value:id){
    retain(env,value);
    let host=env.objc.require_host_object::<Storage>(value);let (interface,handle)=(host.interface,host.handle);
    let (status,copies)=call(env,1,handle,interface);
    env.objc.require_host_object_mut::<Storage>(value).copies.extend(copies);
    release(env,value);
    assert_eq!(status,1,"Native glyph interface synchronization failed");
}
pub(super) fn dealloc(env:&mut Environment,value:id){
    let host=env.objc.require_host_object_mut::<Storage>(value);
    let (interface,handle)=(host.interface,host.handle);host.handle=0;
    let copies=std::mem::take(&mut host.copies);
    if cfg!(target_os="ios")&&handle!=0 {
        let (_,more)=call(env,2,handle,interface);for copy in more{release(env,copy);}
    }
    for copy in copies{release(env,copy);}release(env,interface);env.objc.dealloc_object(value,&mut env.mem);
}
