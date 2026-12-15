/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Original data-source completion is (representation,error); public catalog
//! completions receive a single image/analysis/array. Own each request across
//! synchronous completion, asynchronous completion and cancellation/disposal.
use super::*;
use crate::libc::blocks::{self,host};
#[derive(Default)]
struct Request{catalog:id,block:ConstVoidPtr,kind:i32,algorithm:i32,done:bool,loading:bool,generation:u64}
impl HostObject for Request{}
#[derive(Default)]
struct Representation{image:id,size:CGSize,token:id}
impl HostObject for Representation{}
fn set_image(env:&mut Environment,catalog:id,image:id){
    if env.objc.borrow::<Catalog>(catalog).image==image{return;}
    retain(env,image);let h=env.objc.borrow_mut::<Catalog>(catalog);let old=std::mem::replace(&mut h.image,image);let analyses=std::mem::take(&mut h.analyses);
    release(env,old);for(_,value)in analyses{release(env,value);}
}
fn finish(env:&mut Environment,request:id,image:id){
    retain(env,request);let h=env.objc.borrow_mut::<Request>(request);
    if h.done{release(env,request);return;}
    h.done=true;let(catalog,block,kind,algorithm,loading,generation)=(h.catalog,h.block,h.kind,h.algorithm,h.loading,h.generation);
    if loading{let h=env.objc.borrow_mut::<Catalog>(catalog);h.loading=h.loading.saturating_sub(1);}
    let current=env.objc.borrow::<Catalog>(catalog).generation==generation;
    if current{set_image(env,catalog,image);}retain(env,image);
    let result=match kind{1=>if current{color_analysis(env,catalog,algorithm)}else{let result=super::super::artwork_color::analyze_image(env,image,algorithm);autorelease(env,result)},2=>focus(env,image),_=>image};retain(env,result);
    if !block.is_null(){let invoke:u32=env.mem.read(block.cast::<u32>()+3);let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,result));}
    if current{configure(env,catalog);}release(env,result);release(env,image);release(env,request);
}
fn completed(env:&mut Environment,block:ConstVoidPtr,representation:id,error:id){
    let request=host::capture(env,block);
    let image=if representation!=nil{msg![env;representation image]}else{nil};
    if error!=nil{log!("[ARTWORK-REQUEST] data source returned an error");}
    finish(env,request,image);
}
pub(super) fn request(env:&mut Environment,catalog:id,block:ConstVoidPtr,kind:i32,algorithm:i32){
    if block.is_null()&&kind>=0{return;}
    retain(env,catalog);let block=blocks::copy(env,block);
    let class=env.objc.get_known_class("ONArtworkRequest",&mut env.mem);
    let generation=env.objc.borrow::<Catalog>(catalog).generation;
    let request=env.objc.alloc_object(class,Box::new(Request{catalog,block,kind,algorithm,generation,..Default::default()}),&mut env.mem);
    let source:id=msg![env;catalog dataSource];retain(env,source);
    if source==nil{let image=env.objc.borrow::<Catalog>(catalog).image;finish(env,request,image);}
    else{
        let existing=if env.objc.object_has_method_named(&env.mem,source,"existingRepresentationForArtworkCatalog:"){msg![env;source existingRepresentationForArtworkCatalog:catalog]}else{nil};retain(env,existing);
        let best=existing!=nil&&env.objc.object_has_method_named(&env.mem,source,"isRepresentation:bestRepresentationForArtworkCatalog:")&&msg![env;source isRepresentation:existing bestRepresentationForArtworkCatalog:catalog];
        if best{let image:id=msg![env;existing image];finish(env,request,image);}
        else if env.objc.object_has_method_named(&env.mem,source,"loadRepresentationForArtworkCatalog:completionHandler:"){
            env.objc.borrow_mut::<Request>(request).loading=true;env.objc.borrow_mut::<Catalog>(catalog).loading+=1;
            let invoke:crate::dyld::HostFunction=&(completed as fn(&mut Environment,ConstVoidPtr,id,id));
            let completion=host::create(env,request,invoke);
            ()=msg![env;source loadRepresentationForArtworkCatalog:catalog completionHandler:completion];blocks::release_block(env,completion);
        }else{let image:id=msg![env;existing image];finish(env,request,image);}
        release(env,existing);
    }
    release(env,source);release(env,request);
}
pub(super) fn refresh(env:&mut Environment,catalog:id){
    let h=env.objc.borrow::<Catalog>(catalog);if h.configuration.is_null()||h.destination.is_null(){return;}
    request(env,catalog,ConstVoidPtr::null(),-1,0);
}
fn focus(env:&mut Environment,image:id)->id{
    if image==nil{return nil;}
    let cg:id=msg![env;image CGImage];if cg==nil{return nil;}
    let input=crate::frameworks::core_graphics::cg_image::borrow_image(&env.objc,cg);let(w,h)=input.dimensions();
    let mut rectangles=[0.0f32;256];
    #[cfg(target_os="ios")]
    let count=unsafe{extern "C"{fn oldnewios_image_focus(input:*const u8,w:u32,h:u32,length:usize,rectangles:*mut f32,capacity:usize)->i32;}
        oldnewios_image_focus(input.pixels().as_ptr(),w,h,input.pixels().len(),rectangles.as_mut_ptr(),rectangles.len()/4)};
    #[cfg(not(target_os="ios"))]
    let count:i32={let _=(input,w,h,&mut rectangles);-1};
    if count<=0{return nil;}
    let mut values=Vec::new();for r in rectangles.chunks_exact(4).take(count as usize){let rect=CGRect{origin:crate::frameworks::core_graphics::CGPoint{x:r[0],y:r[1]},size:CGSize{width:r[2],height:r[3]}};let value:id=msg_class![env;NSValue valueWithCGRect:rect];retain(env,value);values.push(value);}
    let result=ns_array::from_vec(env,values);autorelease(env,result)
}
pub(crate) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation ONArtworkRequest:NSObject
- (())dealloc{let h=env.objc.borrow::<Request>(this);let(c,b,loading,done)=(h.catalog,h.block,h.loading,h.done);if loading&&!done{let h=env.objc.borrow_mut::<Catalog>(c);h.loading=h.loading.saturating_sub(1);}blocks::release_block(env,b);release(env,c);env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation MPArtworkRepresentation:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Representation>::default(),&mut env.mem)}
+ (id)representationWithSize:(CGSize)size image:(id)image{let value:id=msg![env;this new];()=msg![env;value setImage:image];()=msg![env;value setRepresentationSize:size];autorelease(env,value)}
- (id)image{env.objc.borrow::<Representation>(this).image}
- (())setImage:(id)value{retain(env,value);let old=std::mem::replace(&mut env.objc.borrow_mut::<Representation>(this).image,value);release(env,old);}
- (CGSize)representationSize{env.objc.borrow::<Representation>(this).size}
- (())setRepresentationSize:(CGSize)value{env.objc.borrow_mut::<Representation>(this).size=value;}
- (id)representationToken{env.objc.borrow::<Representation>(this).token}
- (())setRepresentationToken:(id)value{retain(env,value);let old=std::mem::replace(&mut env.objc.borrow_mut::<Representation>(this).token,value);release(env,old);}
- (())dealloc{let h=env.objc.borrow::<Representation>(this);let(i,t)=(h.image,h.token);release(env,i);release(env,t);env.objc.dealloc_object(this,&mut env.mem);}
@end
};
