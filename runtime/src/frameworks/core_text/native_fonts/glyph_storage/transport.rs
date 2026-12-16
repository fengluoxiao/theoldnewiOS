/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Synchronous CoreText callbacks re-enter the original glyph-interface
//! subclass. A native object never keeps a pointer to an Environment.
use super::*;
use crate::{mem::SafeRead,objc::{ObjC,release,retain,weak}};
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
pub(crate) struct Snapshot {
    pub(crate) count:i64,pub(crate) glyphs:*const u16,pub(crate) advances:*const f64,pub(crate) props:*const u32,
    pub(crate) indexes:*const i64,pub(crate) absorbed:*const i64,
}
#[repr(C)]
pub(crate) struct Message {
    pub(crate) opcode:u32,pub(crate) reserved:u32,pub(crate) index:i64,pub(crate) other:i64,
    pub(crate) x:f64,pub(crate) y:f64,pub(crate) result:u64,pub(crate) snapshot:Snapshot,
}
const _:()=assert!(std::mem::size_of::<Snapshot>()==48);
const _:()=assert!(std::mem::size_of::<Message>()==96);
extern "C" {
    fn oldnewios_ct_set_guest_thread(thread:u64);
    fn oldnewios_ct_glyph_call(operation:u32,handle:u64,guest:u32,
        callback:extern "C" fn(*mut c_void,u32,*mut Message)->i32,context:*mut c_void)->u64;
    fn oldnewios_ct_glyph_scope_enter(callback:extern "C" fn(*mut c_void,u32,*mut Message)->i32,context:*mut c_void)->u64;
    fn oldnewios_ct_glyph_scope_leave(scope:u64)->i32;
}
pub(crate) fn thread_switched(thread:usize){
    #[cfg(target_os="ios")]
    unsafe{oldnewios_ct_set_guest_thread(thread as u64);}
    #[cfg(not(target_os="ios"))]
    let _=thread;
}
pub(super) struct Storage {
    interface:MutPtr<id>,handle:u64,copies:Vec<id>,
    registry:Rc<RefCell<HashMap<u64,id>>>,identity:Rc<Cell<id>>,
}
impl HostObject for Storage {}
impl Drop for Storage {
    fn drop(&mut self){
        let mut registry=self.registry.borrow_mut();
        if registry.get(&self.handle)==Some(&self.identity.get()){registry.remove(&self.handle);}
        drop(registry);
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
struct Frame {env:*mut Environment,arrays:Arrays,copies:Vec<id>,bytes:Vec<Vec<u8>>,panic:Option<Box<dyn Any+Send>>}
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
fn execute_callback(frame:&mut Frame,interface:u32,message:&mut Message) {
    if message.opcode>=20 {
        let target=id::from_bits(interface);let env=unsafe{&mut *frame.env};retain(env,target);
        let result=catch_unwind(AssertUnwindSafe(||super::super::mutable_layout::invoke(env,target,message)));
        release(env,target);
        match result {
            Ok((copies,bytes))=>{
                frame.copies.extend(copies);
                if let Some(bytes)=bytes{
                    frame.bytes.push(bytes);
                    message.result=frame.bytes.last().unwrap().as_ptr()as u64;
                }
            },
            Err(error)=>std::panic::resume_unwind(error),
        };return;
    }
    // Native storage borrows the original interface (its initializer performs
    // a plain ivar store). A zeroing slot prevents both a retain cycle and
    // callbacks accidentally targeting an unrelated object at a reused address.
    let slot=MutPtr::<id>::from_bits(interface);
    let env=unsafe{&mut *frame.env};
    let target=weak::objc_loadWeakRetained(env,slot);
    let result=catch_unwind(AssertUnwindSafe(||{
        assert_ne!(target,nil,"Original glyph interface was released before its native callback");
        execute(frame,target,message);
    }));
    let env=unsafe{&mut *frame.env};release(env,target);
    if let Err(error)=result{std::panic::resume_unwind(error);}
}
extern "C" fn callback(context:*mut c_void,interface:u32,message:*mut Message)->i32 {
    if context.is_null()||message.is_null(){return 0;}
    let frame=unsafe{&mut *context.cast::<Frame>()};
    if frame.panic.is_some(){return 0;}
    // Include target lookup, temporary retain and cleanup in the outer
    // boundary too. No Rust panic may unwind through the C/CoreText frame.
    match catch_unwind(AssertUnwindSafe(||execute_callback(frame,interface,unsafe{&mut *message}))) {
        Ok(())=>1,Err(error)=>{frame.panic=Some(error);0},
    }
}
fn call(env:&mut Environment,operation:u32,handle:u64,interface:MutPtr<id>)->(u64,Vec<id>) {
    assert!(cfg!(target_os="ios"),"Glyph transport requires a native iOS27 host");
    thread_switched(env.current_thread);
    let mut frame=Frame{env,arrays:Arrays::default(),copies:Vec::new(),bytes:Vec::new(),panic:None};
    let result=unsafe{oldnewios_ct_glyph_call(operation,handle,interface.to_bits(),callback,
        (&mut frame as *mut Frame).cast())};
    if let Some(error)=frame.panic{std::panic::resume_unwind(error);}
    (result,frame.copies)
}
/// Scope arbitrary native text operations as well as explicit storage calls.
/// A run/line can enter the original interface while shaping, syncing or
/// releasing; its native object must never retain an Environment pointer.
pub(crate) fn scoped<R>(env:&mut Environment,body:impl FnOnce()->R)->(R,Vec<id>) {
    scoped_with_env(env,|_|body())
}
pub(crate) fn scoped_with_env<R>(env:&mut Environment,body:impl FnOnce(&mut Environment)->R)->(R,Vec<id>) {
    assert!(cfg!(target_os="ios"),"Native text callbacks require iOS27");
    thread_switched(env.current_thread);
    let mut frame=Frame{env,arrays:Arrays::default(),copies:Vec::new(),bytes:Vec::new(),panic:None};
    let scope=unsafe{oldnewios_ct_glyph_scope_enter(callback,(&mut frame as *mut Frame).cast())};
    assert_ne!(scope,0,"Cannot allocate native text callback scope");
    // Always unlink the native frame before propagating a Rust panic. Both
    // guest callbacks and the operation body may fail, independently.
    let result=catch_unwind(AssertUnwindSafe(||body(env)));
    let valid=unsafe{oldnewios_ct_glyph_scope_leave(scope)};
    if let Some(error)=frame.panic{std::panic::resume_unwind(error);}
    let result=match result{Ok(result)=>result,Err(error)=>std::panic::resume_unwind(error)};
    assert_eq!(valid,1,"Native text callback failed");
    (result,frame.copies)
}
pub(crate) fn add_copies(env:&mut Environment,owner:id,copies:Vec<id>){
    env.objc.require_host_object_mut::<Storage>(owner).copies.extend(copies);
}
pub(crate) fn is_storage(env:&Environment,value:id)->bool{
    env.objc.get_host_object(value).is_some_and(|host|host.as_any().is::<Storage>())
}
pub(crate) fn native_handle(env:&Environment,value:id)->u64 {
    env.objc.require_host_object::<Storage>(value).handle
}
/// Takes a native +1 and preserves the identity of an already bridged storage.
pub(crate) fn wrap_storage(env:&mut Environment,handle:u64,interface:MutPtr<id>,copies:Vec<id>)->id {
    if handle==0{return nil;}
    let registry=env.framework_state.core_text.glyph_objects.clone();
    let previous=registry.borrow().get(&handle).copied();
    if let Some(previous)=previous {
        let matches=env.objc.get_host_object(previous).and_then(|host|host.as_any().downcast_ref::<Storage>())
            .is_some_and(|storage|storage.handle==handle);
        if matches {
            retain(env,previous);add_copies(env,previous,copies);
            unsafe{ffi::oldnewios_ct_release(handle);}
            if !interface.is_null(){weak::objc_destroyWeak(env,interface);env.mem.free(interface.cast());}
            return previous;
        }
        registry.borrow_mut().remove(&handle);
    }
    let identity=Rc::new(Cell::new(nil));
    let class=env.objc.get_known_class("_OldNewiOSCTGlyphStorage",&mut env.mem);
    let value=env.objc.alloc_object(class,Box::new(Storage{interface,handle,copies,registry:registry.clone(),identity:identity.clone()}),&mut env.mem);
    identity.set(value);registry.borrow_mut().insert(handle,value);value
}
pub(super) fn create(env:&mut Environment,interface:id)->id {
    if interface==nil||!cfg!(target_os="ios"){return nil;}
    retain(env,interface);
    let slot=env.mem.alloc_and_write(nil);weak::objc_initWeak(env,slot,interface);
    let (handle,copies)=call(env,0,0,slot);
    if handle==0 {
        for copy in copies{release(env,copy);}
        weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());release(env,interface);
        log!("[CORETEXT] native glyph storage creation failed");return nil;
    }
    let value=wrap_storage(env,handle,slot,copies);release(env,interface);value
}
pub(super) fn interface(env:&Environment,value:id)->id {
    let slot=env.objc.require_host_object::<Storage>(value).interface;
    if slot.is_null(){nil}else{env.mem.read(slot)}
}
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
    let (interface,handle)=(host.interface,host.handle);
    if host.registry.borrow().get(&handle)==Some(&value){host.registry.borrow_mut().remove(&handle);}
    host.handle=0;
    let copies=std::mem::take(&mut host.copies);
    if cfg!(target_os="ios")&&handle!=0 {
        let (_,more)=call(env,2,handle,interface);for copy in more{release(env,copy);}
    }
    for copy in copies{release(env,copy);}
    if !interface.is_null(){weak::objc_destroyWeak(env,interface);env.mem.free(interface.cast());}
    env.objc.dealloc_object(value,&mut env.mem);
}
