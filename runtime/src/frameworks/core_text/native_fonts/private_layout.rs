/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Original UIFoundation's private run/line boundary. Layout policy stays in
//! the original framework; native CoreText owns the actual shaping objects.
use super::*;
use super::glyph_storage::transport;
const RUN:u32=5;
extern "C" {
    fn oldnewios_ct_private_layout(operation:u32,handle:u64,handles:*const u64,count:u32,
        location:i32,length:i32,a:f64,b:f64,flags:u64,out:*mut f64)->u64;
}

pub(crate) fn keep_copies(env:&mut Environment,owners:&[id],copies:Vec<id>){
    if copies.is_empty(){return;}
    let Some(&owner)=owners.iter().find(|&&owner|transport::is_storage(env,owner)||mutable_layout::is_context(env,owner))else{
        for copy in copies{release(env,copy);}
        panic!("Native text operation copied a guest interface without a storage owner");
    };
    let mut fresh=Vec::new();
    for copy in copies {
        // A native copy may share a previously supplied binding. Keeping an
        // extra reference to our own owner would create a cycle.
        if owners.contains(&copy){release(env,copy);}else{fresh.push(copy);}
    }
    if transport::is_storage(env,owner){transport::add_copies(env,owner,fresh);}
    else{mutable_layout::add_leases(env,owner,fresh);}
}
pub(super) fn attach(env:&mut Environment,value:id,owners:&[id]){
    if value==nil{return;}
    for &owner in owners {
        if owner!=nil&&!native(env,value).callback_owners.borrow().contains(&owner){
            retain(env,owner);native(env,value).callback_owners.borrow_mut().push(owner);
        }
    }
}
pub(super) fn inherit(env:&mut Environment,value:id,source:id){
    let owners=native(env,source).callback_owners.borrow().clone();attach(env,value,&owners);
}
pub(super) fn scoped_object<R>(env:&mut Environment,value:id,body:impl FnOnce()->R)->R{
    scoped_context(env,value,|_|body())
}
pub(super) fn scoped_context<R>(env:&mut Environment,value:id,body:impl FnOnce(&mut Environment)->R)->R{
    retain(env,value);
    let owners=native(env,value).callback_owners.borrow().clone();
    let(result,copies)=transport::scoped_with_env(env,body);
    keep_copies(env,&owners,copies);release(env,value);result
}
pub(super) fn sources(env:&mut Environment,handles:&[u64])->Vec<id>{
    let registry=env.framework_state.core_text.objects.clone();
    let values:Vec<_>=registry.borrow().iter().filter_map(|(&(handle,_,_),&value)|
        (handle!=0&&handles.contains(&handle)).then_some(value)).collect();
    for &value in &values{retain(env,value);}values
}
fn call(env:&mut Environment,op:u32,value:id,handles:&[u64],range:CFRange,a:f64,b:f64,flags:u64)->(u64,[f64;2]){
    if !cfg!(target_os="ios"){return (0,[0.0;2]);}
    let handle=if value==nil{0}else{native(env,value).handle};
    let owners=if value==nil{Vec::new()}else{native(env,value).callback_owners.borrow().clone()};
    // The caller retains value and the run-array snapshot across any guest
    // callback. No borrow of a host-object map survives native reentrancy.
    let mut out=[0.0;2];
    let (status,copies)=transport::scoped(env,||unsafe{oldnewios_ct_private_layout(op,handle,
        handles.as_ptr(),u32::try_from(handles.len()).expect("Too many CoreText runs"),
        range.location,range.length,a,b,flags,out.as_mut_ptr())});
    keep_copies(env,&owners,copies);(status,out)
}
fn index(value:f64)->i32{
    assert!(value.is_finite()&&value.fract()==0.0&&value>=i32::MIN as f64&&value<=i32::MAX as f64,
        "Native text index does not fit the original CFIndex ABI");value as i32
}
pub(super) fn snapshot(env:&mut Environment,array:id)->(Vec<id>,Vec<u64>){
    let immutable:id=msg![env;array copy];let count:u32=msg![env;immutable count];
    let mut runs=Vec::new();let mut handles=Vec::new();
    for i in 0..count {
        let run:id=msg![env;immutable objectAtIndex:i];
        let handle=require(env,run,RUN).expect("Original run array contains a non-CoreText run");
        retain(env,run);runs.push(run);handles.push(handle);
    }
    release(env,immutable);(runs,handles)
}
pub(super) fn owners(env:&Environment,runs:&[id])->Vec<id>{
    let mut owners=Vec::new();
    for &run in runs{for &owner in native(env,run).callback_owners.borrow().iter(){
        if !owners.contains(&owner){owners.push(owner);}
    }}owners
}
/// Get-rule storage faces are owned by the run. Its independent retention
/// keeps the actual original interface and copied glyph arrays alive too.
fn CTRunGetGlyphStorage(env:&mut Environment,value:id,out:MutPtr<CFRange>)->id {
    if require(env,value,RUN).is_none(){return nil;}
    retain(env,value);
    let (handle,range)=call(env,1,value,&[],CFRange::default(),0.0,0.0,0);
    let storage=transport::wrap_storage(env,handle,MutPtr::null(),Vec::new());
    if storage!=nil {
        attach(env,value,&[storage]);
        if !out.is_null(){env.mem.write(out,CFRange{location:index(range[0]),length:index(range[1])});}
        release(env,storage);
    }
    release(env,value);storage
}
fn CTLineCreateWithRunArray(env:&mut Environment,array:id)->id{
    if array==nil||!cfg!(target_os="ios"){return nil;}
    retain(env,array);let(runs,handles)=snapshot(env,array);let roots=owners(env,&runs);
    let mut out=[0.0;2];
    let (handle,copies)=transport::scoped(env,||unsafe{oldnewios_ct_private_layout(0,0,
        handles.as_ptr(),handles.len()as u32,0,0,0.0,0.0,0,out.as_mut_ptr())});
    keep_copies(env,&roots,copies);
    let line=wrap(env,handle,layout::LINE,false);
    attach(env,line,&roots);
    for run in runs{release(env,run);}release(env,array);line
}
/// A sync invalidates Get-pointer snapshots, including independently retained
/// run faces previously obtained from this line. The original constructor
/// copies run references into a vector; later edits to the input CFArray do
/// not replace the line's runs, and sync must not invent that behavior.
fn invalidate(env:&mut Environment,value:id){
    let keys:Vec<_>=native(env,value).children.borrow().keys().copied().collect();
    for key in keys {
        let child=native(env,value).children.borrow_mut().remove(&key).unwrap();
        if native(env,value).kind==layout::LINE&&key==0 {
            let count:u32=msg![env;child count];
            for i in 0..count{let run:id=msg![env;child objectAtIndex:i];if object(env,run).is_some(){invalidate(env,run);}}
        }
        release(env,child);
    }
    let buffers=std::mem::take(&mut *native(env,value).buffers.borrow_mut());
    for buffer in buffers.into_values(){env.mem.free(buffer);}
}
fn CTRunSyncWithStorage(env:&mut Environment,value:id){
    if require(env,value,RUN).is_none(){return;}
    retain(env,value);
    let(status,_)=call(env,2,value,&[],CFRange::default(),0.0,0.0,0);
    if status==1{invalidate(env,value);}else{panic!("Native CoreText run synchronization unavailable");}
    release(env,value);
}
fn CTLineSyncWithRuns(env:&mut Environment,value:id){
    if require(env,value,layout::LINE).is_none(){return;}
    retain(env,value);
    let(status,_)=call(env,3,value,&[],CFRange::default(),0.0,0.0,0);
    if status==1{invalidate(env,value);}else{panic!("Native CoreText line synchronization unavailable");}
    release(env,value);
}
fn CTRunGetInitialAdvance(env:&mut Environment,value:id)->CGSize{
    if require(env,value,RUN).is_none(){return CGSize::default();}
    retain(env,value);let(status,out)=call(env,4,value,&[],CFRange::default(),0.0,0.0,0);release(env,value);
    assert_eq!(status,1,"Native CoreText initial-advance operation unavailable");
    CGSize{width:out[0]as f32,height:out[1]as f32}
}
fn line(env:&mut Environment,value:id,op:u32,range:CFRange,a:f64,b:f64,flags:u64)->id{
    if require(env,value,layout::LINE).is_none(){return nil;}
    retain(env,value);let(handle,_)=call(env,op,value,&[],range,a,b,flags);
    let result=wrap(env,handle,layout::LINE,false);inherit(env,result,value);release(env,value);result
}
fn CTLineCreateFromLineWithOffset(env:&mut Environment,value:id,range:CFRange,offset:f64)->id{
    line(env,value,5,range,offset,0.0,0)
}
fn CTLineCreateJustifiedLineWithOptions(env:&mut Environment,value:id,factor:f32,width:f64,options:u32)->id{
    line(env,value,6,CFRange::default(),factor as f64,width,options as u64)
}
fn suggest(env:&mut Environment,value:id,start:i32,width:f64,offset:f64,cluster:bool)->i32{
    if require(env,value,layout::LINE).is_none(){return 0;}
    retain(env,value);let(status,out)=call(env,if cluster{8}else{7},value,&[],CFRange{location:start,length:0},width,offset,0);release(env,value);
    assert_eq!(status,1,"Native CoreText line-break operation unavailable");index(out[0])
}
fn CTLineSuggestLineBreakWithOffset(env:&mut Environment,value:id,start:i32,width:f64,offset:f64)->i32{suggest(env,value,start,width,offset,false)}
fn CTLineSuggestClusterBreakWithOffset(env:&mut Environment,value:id,start:i32,width:f64,offset:f64)->i32{suggest(env,value,start,width,offset,true)}
pub(crate) const FUNCTIONS:FunctionExports=&[
    export_c_func!(CTLineCreateWithRunArray(_)),export_c_func!(CTRunGetGlyphStorage(_,_)),
    export_c_func!(CTRunSyncWithStorage(_)),export_c_func!(CTLineSyncWithRuns(_)),export_c_func!(CTRunGetInitialAdvance(_)),
    export_c_func!(CTLineCreateFromLineWithOffset(_,_,_)),export_c_func!(CTLineCreateJustifiedLineWithOptions(_,_,_,_)),
    export_c_func!(CTLineSuggestLineBreakWithOffset(_,_,_,_)),export_c_func!(CTLineSuggestClusterBreakWithOffset(_,_,_,_)),
];
