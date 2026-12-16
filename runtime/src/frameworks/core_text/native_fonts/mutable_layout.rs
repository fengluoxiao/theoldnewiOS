/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Mutable CoreText run builders used by original UIFoundation. String,
//! bidi-level and run-copy callbacks continue executing original guest code.
use super::*;
use crate::{abi::{CallFromHost,GuestFunction},mem::ConstPtr};
use super::glyph_storage::transport::{self,Message};
const RUN:u32=5;
const TYPESETTER:u32=6;
struct Context {
    handle:u64,string:GuestFunction,bidi:GuestFunction,copy_run:GuestFunction,
    user:MutVoidPtr,roots:Vec<id>,leases:Vec<id>,
}
impl HostObject for Context {}
impl Drop for Context {
    fn drop(&mut self){
        #[cfg(target_os="ios")]
        if self.handle!=0{unsafe{ffi::oldnewios_ct_release(self.handle);}}
    }
}
extern "C" {
    fn oldnewios_ct_text_context(guest:u32)->u64;
    fn oldnewios_ct_copy_utf16(chars:*const u16,count:u32)->u64;
    fn oldnewios_ct_mutable_runs(storage:u64,location:i32,length:i32,attributes:*const u8,size:usize,
        options:u32,context:u64,has_bidi:u32)->u64;
    fn oldnewios_ct_typesetter_runs(runs:*const u64,count:u32,chars:*const u16,length:u32,context:u64)->u64;
    fn oldnewios_ct_mutable_result(result:u64,index:u32,count:*mut u32,kind:*mut u32)->u64;
}
pub(super) fn is_context(env:&Environment,value:id)->bool{
    env.objc.get_host_object(value).is_some_and(|host|host.as_any().is::<Context>())
}
pub(super) fn add_leases(env:&mut Environment,value:id,leases:Vec<id>){
    env.objc.require_host_object_mut::<Context>(value).leases.extend(leases);
}
fn context(env:&mut Environment,string:GuestFunction,bidi:GuestFunction,copy_run:GuestFunction,
    user:MutVoidPtr,roots:&[id])->id{
    let class=env.objc.get_known_class("_OldNewiOSCTTextCallbacks",&mut env.mem);
    // roots are borrowed here. Each native run/typesetter guest face holds
    // the same roots together with this context; retaining them a second
    // time inside the context would create cycles on recursive run copies.
    let value=env.objc.alloc_object(class,Box::new(Context{handle:0,string,bidi,copy_run,user,roots:roots.to_vec(),leases:Vec::new()}),&mut env.mem);
    let handle=unsafe{oldnewios_ct_text_context(value.to_bits())};
    if handle==0{release(env,value);return nil;}
    env.objc.require_host_object_mut::<Context>(value).handle=handle;value
}
fn utf16(env:&mut Environment,value:id)->Vec<u16>{
    retain(env,value);let count:u32=msg![env;value length];
    if count==0{release(env,value);return Vec::new();}
    let pointer=env.mem.alloc(count.checked_mul(2).expect("Original string length overflow")).cast::<u16>();
    let range=NSRange{location:0,length:count};()=msg![env;value getCharacters:pointer range:range];
    let result=(0..count).map(|i|env.mem.read(pointer+i)).collect();
    env.mem.free(pointer.cast());release(env,value);result
}
fn index(value:i64)->i32{i32::try_from(value).expect("Native text callback index does not fit original CFIndex")}
/// Called only within a thread-keyed production callback frame. Returned
/// bytes stay alive until the native bridge copies them into its own storage.
pub(crate) fn invoke(env:&mut Environment,value:id,message:&mut Message)->(Vec<id>,Option<Vec<u8>>){
    let state=env.objc.require_host_object::<Context>(value);
    let (string,bidi,copy_run,user,roots)=(state.string,state.bidi,state.copy_run,state.user,state.roots.clone());
    let start=index(message.index);let length=index(message.other);
    match message.opcode {
        20=>{
            assert!(!string.to_ptr().is_null(),"Missing original string callback");
            let result:id=string.call_from_host(env,(start,length,user));
            if result==nil{message.result=0;return (Vec::new(),None);}
            let chars=utf16(env,result);release(env,result); // Original callback returns a +1 CFString.
            message.result=unsafe{oldnewios_ct_copy_utf16(chars.as_ptr(),chars.len()as u32)};
            (Vec::new(),None)
        },
        21=>{
            assert!(!bidi.to_ptr().is_null(),"Missing original bidi callback");
            let count=u32::try_from(length).expect("Negative native bidi range");
            let pointer:ConstPtr<u8>=bidi.call_from_host(env,(start,length,user));
            if pointer.is_null(){message.result=0;return (Vec::new(),None);}
            let bytes=env.mem.bytes_at(pointer,count).to_vec();
            (Vec::new(),Some(bytes))
        },
        22=>{
            assert!(!copy_run.to_ptr().is_null(),"Missing original run-copy callback");
            assert_ne!(message.result,0,"Native run-copy callback supplied no run");
            let native_run=unsafe{ffi::oldnewios_ct_retain(message.result)};
            let run=wrap(env,native_run,RUN,false);private_layout::attach(env,run,&roots);
            let result:id=copy_run.call_from_host(env,(run,start,user));
            if result==nil{release(env,run);message.result=0;return (Vec::new(),None);}
            let handle=require(env,result,RUN).expect("Original run-copy callback did not return a CoreText run");
            let leases=native(env,result).callback_owners.borrow().clone();
            for &lease in &leases{retain(env,lease);}
            message.result=unsafe{ffi::oldnewios_ct_retain(handle)};
            release(env,result);release(env,run);(leases,None)
        },
        _=>panic!("Unknown native mutable-text callback {}",message.opcode),
    }
}
fn result(env:&mut Environment,handle:u64,owners:&[id])->id{
    if handle==0{return nil;}
    let mut count=0;let mut kind=0;
    // Querying the actual native CF type does not shape or invoke callbacks.
    unsafe{oldnewios_ct_mutable_result(handle,u32::MAX,&mut count,&mut kind);}
    let value=if kind==1{
        let run=wrap(env,handle,RUN,false);private_layout::attach(env,run,owners);run
    }else if kind==2{
        let array:id=msg_class![env;NSMutableArray new];
        for i in 0..count{
            let child=unsafe{oldnewios_ct_mutable_result(handle,i,&mut count,&mut kind)};
            assert_ne!(child,0,"Native mutable run array contained a non-run");
            let run=wrap(env,child,RUN,false);private_layout::attach(env,run,owners);
            ()=msg![env;array addObject:run];release(env,run);
        }
        let value:id=msg![env;array copy];release(env,array);
        let(_,copies)=transport::scoped(env,||unsafe{ffi::oldnewios_ct_release(handle)});
        private_layout::keep_copies(env,owners,copies);value
    }else{
        let(_,copies)=transport::scoped(env,||unsafe{ffi::oldnewios_ct_release(handle)});
        private_layout::keep_copies(env,owners,copies);
        panic!("Native mutable text constructor returned an unsupported CF type");
    };value
}
fn CTRunCreateMutableRunsWithStorageAndOptions(env:&mut Environment,storage:id,range:CFRange,attrs:id,
    options:u32,string:GuestFunction,bidi:GuestFunction,user:MutVoidPtr)->id{
    if storage==nil||attrs==nil||string.to_ptr().is_null()||!cfg!(target_os="ios"){return nil;}
    if range.location<0||range.length<0{return nil;}
    let handle=transport::native_handle(env,storage);retain(env,storage);retain(env,attrs);
    let encoded=codec::encode_owned(env,attrs).expect("Unsupported original mutable-run attributes");release(env,attrs);
    let mut bytes=Vec::new();plist::to_writer_binary(&mut bytes,&encoded.tree).expect("Mutable-run attribute encoding failed");
    let context=context(env,string,bidi,GuestFunction::default(),user,&[storage]);
    if context==nil{release(env,storage);return nil;}
    let native_context=env.objc.require_host_object::<Context>(context).handle;
    let owners=[storage,context];
    let(handle,copies)=transport::scoped(env,||unsafe{oldnewios_ct_mutable_runs(handle,range.location,range.length,
        bytes.as_ptr(),bytes.len(),options,native_context,u32::from(!bidi.to_ptr().is_null()))});
    private_layout::keep_copies(env,&owners,copies);
    let result=result(env,handle,&owners);release(env,context);release(env,storage);drop(encoded);result
}
fn CTTypesetterCreateWithRunArray(env:&mut Environment,array:id,string:id,copy_run:GuestFunction,user:MutVoidPtr)->id{
    if array==nil||!cfg!(target_os="ios"){return nil;}
    retain(env,array);let(runs,handles)=private_layout::snapshot(env,array);release(env,array);
    let chars=if string==nil{Vec::new()}else{utf16(env,string)};let mut owners=private_layout::owners(env,&runs);
    let context=if copy_run.to_ptr().is_null(){nil}else{
        context(env,GuestFunction::default(),GuestFunction::default(),copy_run,user,&owners)
    };
    if !copy_run.to_ptr().is_null()&&context==nil{for run in runs{release(env,run);}return nil;}
    let native_context=if context==nil{0}else{env.objc.require_host_object::<Context>(context).handle};
    if context!=nil{owners.push(context);}
    let(handle,copies)=transport::scoped(env,||unsafe{oldnewios_ct_typesetter_runs(handles.as_ptr(),handles.len()as u32,
        if string==nil{std::ptr::null()}else{chars.as_ptr()},chars.len()as u32,native_context)});
    private_layout::keep_copies(env,&owners,copies);
    let value=wrap(env,handle,TYPESETTER,false);private_layout::attach(env,value,&owners);
    release(env,context);for run in runs{release(env,run);}value
}
pub(crate) const FUNCTIONS:FunctionExports=&[
    export_c_func!(CTRunCreateMutableRunsWithStorageAndOptions(_,_,_,_,_,_,_)),
    export_c_func!(CTTypesetterCreateWithRunArray(_,_,_,_)),
];
pub(crate) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation _OldNewiOSCTTextCallbacks:NSObject
- (())dealloc {
    let leases=std::mem::take(&mut env.objc.require_host_object_mut::<Context>(this).leases);
    for lease in leases{release(env,lease);}env.objc.dealloc_object(this,&mut env.mem);
}
@end
};
