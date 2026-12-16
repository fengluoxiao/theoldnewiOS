/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Independent CoreText/Quartz font transport for the original UIKit provider.
//! The concrete CF font is a UIFont subclass, as the original font factory
//! expects. Its data/metrics come from native CoreText, never a UIFont factory.
use super::*;
use crate::frameworks::core_graphics::cg_affine_transform::CGAffineTransform;
use crate::frameworks::foundation::ns_property_list_serialization::deserialize_plist;
use crate::objc::{release, NSZonePtr, ObjC};
use plist::Value;
use std::{cell::{Cell,RefCell},collections::HashMap,rc::Rc};
use crate::mem::MutVoidPtr;
mod codec;
pub(crate) mod api;
pub(crate) mod layout;
pub(crate) mod extended;
pub(crate) mod glyph_storage;
pub(crate) mod private_layout;
pub(crate) mod mutable_layout;

pub(crate) const FONT: u32 = 1;
pub(crate) const DESCRIPTOR: u32 = 2;
pub(crate) const GRAPHICS: u32 = 3;
const FONT_CLASS: &str = "_OldNewiOSCoreTextFont";
const DESCRIPTOR_CLASS: &str = "_OldNewiOSCoreTextDescriptor";
const GRAPHICS_CLASS: &str = "_OldNewiOSGraphicsFont";

#[derive(Default)]
pub(crate) struct State {
    default_sizes: HashMap<usize,f32>,
    objects: Registry,
    glyph_objects: Rc<RefCell<HashMap<u64,id>>>,
}
type Registry=Rc<RefCell<HashMap<(u64,u32,bool),id>>>;

pub(crate) mod ffi {
    extern "C" {
        pub fn oldnewios_ct_retain(object: u64) -> u64;
        pub fn oldnewios_ct_release(object: u64);
        pub fn oldnewios_ct_free(bytes: *mut std::ffi::c_void);
        pub fn oldnewios_ct_create(op:u32, base:u64, secondary:u64, bytes:*const u8, length:usize,
            size:f32, default_size:f32, matrix:*const f32, argument:u32, mask:u32,
            inherit_zero:u32, zero_size:*mut u8) -> u64;
        pub fn oldnewios_ct_metric(object:u64, kind:u32, metric:u32) -> f64;
        pub fn oldnewios_ct_geometry(object:u64, kind:u32, geometry:u32, out:*mut f32) -> i32;
        pub fn oldnewios_ct_copy_value(object:u64, kind:u32, op:u32, key:*const u8, length:usize,
            argument:u32, options:u32, out_length:*mut u32) -> *mut std::ffi::c_void;
        pub fn oldnewios_ct_characters(object:u64, kind:u32, chars:*const u16, glyphs:*mut u16, count:u32) -> i32;
        pub fn oldnewios_ct_glyph_metrics(object:u64, kind:u32, orientation:i32, glyphs:*const u16,
            count:u32, op:u32, options:u32, out:*mut f32) -> f64;
        pub fn oldnewios_ct_named_glyph(object:u64, kind:u32, name:*const u8, length:usize) -> u16;
        pub fn oldnewios_ct_equal(a:u64,b:u64) -> i32;
        pub fn oldnewios_ct_hash(object:u64) -> u64;
    }
}

struct Native {
    handle:u64, kind:u32, zero:bool, registry:Registry, identity:Rc<Cell<id>>,
    children:RefCell<HashMap<u32,id>>, buffers:RefCell<HashMap<u32,MutVoidPtr>>,
    // Native runs can retain a glyph proxy whose callbacks still target an
    // original guest subclass. Keep the guest storage (and its copies) alive
    // for every independently retained run/line, without a parent/child cycle.
    callback_owners:RefCell<Vec<id>>,
}
impl HostObject for Native {}
impl Drop for Native {
    fn drop(&mut self) {
        let key=(self.handle,self.kind,self.zero);
        let mut registry=self.registry.borrow_mut();
        if registry.get(&key)==Some(&self.identity.get()){registry.remove(&key);}
        drop(registry);
        #[cfg(target_os="ios")]
        if self.handle!=0 {unsafe { ffi::oldnewios_ct_release(self.handle); }}
    }
}
pub(crate) fn object(env:&Environment, value:id) -> Option<(u64,u32)> {
    let native=env.objc.get_host_object(value)?.as_any().downcast_ref::<Native>()?;
    Some((native.handle,native.kind))
}
fn native(env:&Environment,value:id)->&Native {
    env.objc.get_host_object(value).and_then(|object|object.as_any().downcast_ref::<Native>())
        .expect("CoreText transport requires an owned native object")
}
fn require(env:&Environment, value:id, kind:u32) -> Option<u64> {
    object(env,value).filter(|(_,actual)| *actual==kind).map(|(handle,_)|handle)
}
fn wrap(env:&mut Environment, handle:u64, kind:u32, zero:bool) -> id {
    if handle==0 { return nil; }
    let registry=env.framework_state.core_text.objects.clone();let key=(handle,kind,zero);
    let existing=registry.borrow().get(&key).copied();
    if let Some(existing)=existing {
        if object(env,existing)==Some((handle,kind)) && is_zero(env,existing)==zero {
            retain(env,existing);
            // Create/Copy returned another native +1 for the same CF object.
            // The shared guest face already owns one; balance the extra one.
            #[cfg(target_os="ios")]
            unsafe{ffi::oldnewios_ct_release(handle);}
            return existing;
        }
        registry.borrow_mut().remove(&key);
    }
    let name=match kind { FONT=>FONT_CLASS, DESCRIPTOR=>DESCRIPTOR_CLASS, GRAPHICS=>GRAPHICS_CLASS,
        _=>layout::class_name(kind).expect("Unknown CoreText native object kind") };
    let class=env.objc.get_known_class(name,&mut env.mem);
    let identity=Rc::new(Cell::new(nil));
    let value=env.objc.alloc_object(class,Box::new(Native {handle,kind,zero,registry:registry.clone(),identity:identity.clone(),children:RefCell::new(HashMap::new()),buffers:RefCell::new(HashMap::new()),callback_owners:RefCell::new(Vec::new())}),&mut env.mem);
    identity.set(value);registry.borrow_mut().insert(key,value);value
}
fn create(env:&mut Environment, op:u32, base:u64, secondary:u64, tree:Option<&Value>, size:f32,
    matrix:Option<[f32;6]>, argument:u32, mask:u32, kind:u32) -> id {
    create_with_zero(env,op,base,secondary,tree,size,matrix,argument,mask,kind,false)
}
fn create_with_zero(env:&mut Environment, op:u32, base:u64, secondary:u64, tree:Option<&Value>, size:f32,
    matrix:Option<[f32;6]>, argument:u32, mask:u32, kind:u32, inherit_zero:bool) -> id {
    // Keep the complete portable ABI/ownership body type-checked on Windows.
    // Only an iOS host may execute the native service.
    if !cfg!(target_os="ios"){return nil;}
    {
        if !size.is_finite() || size<0.0 || matrix.is_some_and(|m|m.iter().any(|v|!v.is_finite())) { return nil; }
        let mut bytes=Vec::new();
        if let Some(tree)=tree { if plist::to_writer_binary(&mut bytes,tree).is_err() { return nil; } }
        let pointer=if tree.is_some(){bytes.as_ptr()}else{std::ptr::null()};
        let matrix_pointer=matrix.as_ref().map_or(std::ptr::null(),|m|m.as_ptr());
        let default_size=env.framework_state.core_text.default_sizes.get(&(env.current_thread as usize)).copied().unwrap_or(12.0);
        let mut zero=0;
        let handle=unsafe{ffi::oldnewios_ct_create(op,base,secondary,pointer,bytes.len(),size,default_size,matrix_pointer,argument,mask,u32::from(inherit_zero),&mut zero)};
        if handle==0 { log!("[CORETEXT] native font operation {} failed; no UIFont/HLE fallback",op); }
        wrap(env,handle,kind,zero!=0)
    }
}
fn matrix(env:&Environment, pointer:ConstVoidPtr) -> Option<[f32;6]> {
    if pointer.is_null(){return None;}
    let m:CGAffineTransform=env.mem.read(pointer.cast());Some([m.a,m.b,m.c,m.d,m.tx,m.ty])
}
fn attributes(env:&mut Environment, value:id) -> Option<Value> {
    match codec::encode(env,value) { Ok(value)=>Some(value),Err(error)=>{log!("[CORETEXT] attribute conversion failed: {}",error);None} }
}
fn with_descriptor(env:&mut Environment, value:id, body:impl FnOnce(&mut Environment,u64)->id)->id {
    if let Some(handle)=require(env,value,DESCRIPTOR){return body(env,handle);}
    if value==nil{return nil;}
    let base=env.objc.get_known_class("UIFontDescriptor",&mut env.mem);
    if !env.objc.class_is_subclass_of(ObjC::read_isa(value,&env.mem),base){return nil;}
    // Original UIFontDescriptor stores a guest attribute dictionary. It is
    // toll-free at the API boundary, not a native address or HLE host record.
    retain(env,value);
    let attrs:id=msg![env;value fontAttributes];retain(env,attrs);
    let temporary=api::CTFontDescriptorCreateWithAttributes(env,attrs);
    release(env,attrs);
    let result=if let Some(handle)=require(env,temporary,DESCRIPTOR){body(env,handle)}else{nil};
    release(env,temporary);release(env,value);result
}
fn copy_tree(env:&Environment, value:id, op:u32, key:Option<&[u8]>, argument:u32) -> Option<Value> {
    let (handle,kind)=object(env,value)?;
    if kind==FONT && op==1 && key==Some(b"NSFontSizeAttribute".as_slice()) && is_zero(env,value) {
        return Some(codec::node("scalar",Value::Real(0.0)));
    }
    copy_raw_tree(handle,kind,op,key,argument)
}
fn copy_raw_tree(handle:u64,kind:u32,op:u32,key:Option<&[u8]>,argument:u32)->Option<Value> {
    copy_raw_tree_with_options(handle,kind,op,key,argument,0)
}
fn copy_raw_tree_with_options(handle:u64,kind:u32,op:u32,key:Option<&[u8]>,argument:u32,options:u32)->Option<Value> {
    if !cfg!(target_os="ios"){return None;}
    unsafe {
        let mut length=0;
        let pointer=ffi::oldnewios_ct_copy_value(handle,kind,op,key.map_or(std::ptr::null(),|k|k.as_ptr()),
            key.map_or(0,|k|k.len()),argument,options,&mut length);
        if pointer.is_null(){return None;}
        let result=Value::from_reader(std::io::Cursor::new(std::slice::from_raw_parts(pointer.cast::<u8>(),length as usize))).ok();
        ffi::oldnewios_ct_free(pointer);result
    }
}
fn decode_value(env:&mut Environment,tree:Option<Value>)->id {
    let Some(tree)=tree else{return nil;};
    match codec::decode(env,&tree) {Ok(value)=>value,Err(error)=>{log!("[CORETEXT] native attribute conversion failed: {}",error);nil}}
}
pub(crate) fn copy_value(env:&mut Environment, value:id, op:u32, key:Option<&[u8]>, argument:u32) -> id {
    let tree=copy_tree(env,value,op,key,argument);decode_value(env,tree)
}
fn copy_descriptor_value(env:&mut Environment,handle:u64,op:u32,key:Option<&[u8]>)->id {
    decode_value(env,copy_raw_tree(handle,DESCRIPTOR,op,key,0))
}
pub(crate) fn metric(env:&Environment, value:id, index:u32) -> f64 {
    let Some((handle,kind))=object(env,value) else{return 0.0;};
    if kind==FONT && index<=7 && is_zero(env,value){return 0.0;}
    if !cfg!(target_os="ios"){return 0.0;}
    unsafe { ffi::oldnewios_ct_metric(handle,kind,index) }
}
fn geometry(env:&Environment, value:id, index:u32) -> [f32;6] {
    let mut result=[0.0;6];
    if index==1 && is_zero(env,value){return result;}
    if let Some((handle,kind))=object(env,value) {
        if cfg!(target_os="ios"){unsafe {ffi::oldnewios_ct_geometry(handle,kind,index,result.as_mut_ptr());}}
    }
    result
}
pub(crate) fn copy_graphics(env:&mut Environment, font:id) -> id {
    let Some(base)=require(env,font,FONT) else{return nil;};
    create(env,14,base,0,None,0.0,None,0,0,GRAPHICS)
}
fn descriptor(env:&mut Environment, font:id) -> id {
    let Some(base)=require(env,font,FONT) else{return nil;};
    let result=create(env,13,base,0,None,0.0,None,0,0,DESCRIPTOR);
    if result==nil || !is_zero(env,font){return result;}
    let Some(base)=require(env,result,DESCRIPTOR)else{unreachable!()};
    let values=plist::Dictionary::from_iter([("NSFontSizeAttribute",codec::node("scalar",Value::Real(0.0)))]);
    let tree=codec::node("dictionary",Value::Dictionary(values));
    let resized=create(env,11,base,0,Some(&tree),0.0,None,0,0,DESCRIPTOR);release(env,result);resized
}
pub(crate) fn is_zero(env:&Environment,value:id)->bool {
    env.objc.get_host_object(value).and_then(|host|host.as_any().downcast_ref::<Native>()).is_some_and(|value|value.zero)
}
pub(crate) fn type_id(env:&mut Environment,value:id)->Option<i32> {
    if let Some((_,kind))=object(env,value) {
        let name=match kind {FONT=>FONT_CLASS,DESCRIPTOR=>DESCRIPTOR_CLASS,GRAPHICS=>GRAPHICS_CLASS,_=>layout::class_name(kind)?};
        return Some(env.objc.get_known_class(name,&mut env.mem).to_bits()as i32);
    }
    if !crate::frameworks::original_ui::enabled(env) || value==nil{return None;}
    let class=ObjC::read_isa(value,&env.mem);
    for (family,provider)in[("UIFont",FONT_CLASS),("UIFontDescriptor",DESCRIPTOR_CLASS)] {
        let base=env.objc.get_known_class(family,&mut env.mem);
        if env.objc.class_is_subclass_of(class,base) {
            return Some(env.objc.get_known_class(provider,&mut env.mem).to_bits()as i32);
        }
    }
    None
}
fn equal(env:&Environment, a:id, b:id) -> bool {
    if is_zero(env,a)!=is_zero(env,b){return false;}
    let (Some((a,ka)),Some((b,kb)))=(object(env,a),object(env,b))else{return false;};
    if ka!=kb{return false;}
    cfg!(target_os="ios") && unsafe{ffi::oldnewios_ct_equal(a,b)!=0}
}
fn hash(env:&Environment,value:id)->u32 {
    let Some((handle,_))=object(env,value)else{return 0;};
    if cfg!(target_os="ios"){unsafe{ffi::oldnewios_ct_hash(handle)as u32}}else{0}
}
fn dealloc(env:&mut Environment,value:id) {
    let children=std::mem::take(&mut *native(env,value).children.borrow_mut());
    let buffers=std::mem::take(&mut *native(env,value).buffers.borrow_mut());
    for child in children.into_values(){release(env,child);}
    for buffer in buffers.into_values(){env.mem.free(buffer);}
    // Release the native object before its callback destinations. Native
    // destruction itself may use the interface; the normal teardown runs
    // inside a callback scope. Environment teardown uses Drop's no-callback
    // release, as it already does for the other native CF transports.
    let handle=native(env,value).handle;
    let owners=std::mem::take(&mut *native(env,value).callback_owners.borrow_mut());
    if !owners.is_empty() && cfg!(target_os="ios") {
        let key=(handle,native(env,value).kind,native(env,value).zero);
        native(env,value).registry.borrow_mut().remove(&key);
        native_mut(env,value).handle=0;
        let (_,copies)=glyph_storage::transport::scoped(env,||unsafe{ffi::oldnewios_ct_release(handle)});
        private_layout::keep_copies(env,&owners,copies);
    }
    for owner in owners{release(env,owner);}
    env.objc.dealloc_object(value,&mut env.mem);
}
fn native_mut(env:&mut Environment,value:id)->&mut Native {
    env.objc.require_host_object_mut::<Native>(value)
}
pub(super) const CLASSES:ClassExports=objc_classes! {
    (env,this,_cmd);
    // This is the CoreText CF font's concrete ObjC face, not a UIKit class
    // replacement. UIFont's original factories, layout and policy still run.
    @implementation _OldNewiOSCoreTextFont: UIFont
    - (f32)pointSize {metric(env,this,0)as f32}
    - (f32)ascender {metric(env,this,1)as f32}
    - (f32)descender {-(metric(env,this,2)as f32)}
    - (f32)leading {metric(env,this,3)as f32}
    - (f32)capHeight {metric(env,this,4)as f32}
    - (f32)xHeight {metric(env,this,5)as f32}
    - (f32)underlineThickness {metric(env,this,7)as f32}
    - (u32)numberOfGlyphs {metric(env,this,9)as u32}
    - (id)fontName {let value=copy_value(env,this,3,None,0);autorelease(env,value)}
    - (id)familyName {let value=copy_value(env,this,2,None,0);autorelease(env,value)}
    - (id)copyWithZone:(NSZonePtr)_zone {retain(env,this)}
    - (bool)isEqual:(id)other {equal(env,this,other)}
    - (u32)hash {hash(env,this)}
    - (())dealloc {dealloc(env,this);}
    @end
    @implementation _OldNewiOSCoreTextDescriptor: UIFontDescriptor
    + (id)allocWithZone:(NSZonePtr)zone {msg_class![env;UIFontDescriptor allocWithZone:zone]}
    - (id)fontAttributes {let value=copy_value(env,this,0,None,0);autorelease(env,value)}
    - (id)_attributes {let value=copy_value(env,this,0,None,0);autorelease(env,value)}
    - (id)objectForKey:(id)key {let value=api::CTFontDescriptorCopyAttribute(env,this,key);autorelease(env,value)}
    - (id)copyWithZone:(NSZonePtr)_zone {retain(env,this)}
    - (bool)isEqual:(id)other {equal(env,this,other)}
    - (u32)hash {hash(env,this)}
    - (())dealloc {dealloc(env,this);}
    @end
    @implementation _OldNewiOSGraphicsFont: NSObject
    - (id)copyWithZone:(NSZonePtr)_zone {retain(env,this)}
    - (bool)isEqual:(id)other {equal(env,this,other)}
    - (u32)hash {hash(env,this)}
    - (())dealloc {dealloc(env,this);}
    @end
};
