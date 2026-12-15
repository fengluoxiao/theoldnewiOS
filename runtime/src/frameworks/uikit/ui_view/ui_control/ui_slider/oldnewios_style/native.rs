/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Transport the original control API to UIKit; never synthesize a control skin.
use super::*;
use crate::{frameworks::{core_graphics::{cg_color,cg_image},uikit::ui_geometry::UIEdgeInsets},objc::{msg_send,ObjC}};
use plist::{Dictionary,Value};
#[derive(Default)]
pub(super) struct Cache{measured:Option<(Vec<u8>,Value)>,rendered:Option<(Vec<u8>,id)>,busy:bool,reported:bool}
fn array(values:impl IntoIterator<Item=f32>)->Value{Value::Array(values.into_iter().map(|v|Value::Real(v as f64)).collect())}
fn rect(r:CGRect)->Value{array([r.origin.x,r.origin.y,r.size.width,r.size.height])}
fn nil_record()->Value{Value::Dictionary(Dictionary::from_iter([("nil".into(),Value::Boolean(true))]))}
fn image_record(env:&mut Environment,image:id)->Value{
    if image==nil{return nil_record();}
    let size:CGSize=msg![env;image size];
    if size.width<=0.0||size.height<=0.0{return Value::Dictionary(Dictionary::from_iter([("empty".into(),Value::Boolean(true))]));}
    let scale:f32=msg![env;image scale];let caps:UIEdgeInsets=msg![env;image capInsets];let resizing:i32=msg![env;image resizingMode];
    let cg=crate::frameworks::uikit::ui_image::oldnewios_resizable::raster(env,image,size,scale);
    if cg==nil{return nil_record();}let pixels=cg_image::borrow_image(&env.objc,cg);let(w,h)=pixels.dimensions();
    Value::Dictionary(Dictionary::from_iter([("width".into(),Value::Integer(w.into())),("height".into(),Value::Integer(h.into())),("pixels".into(),Value::Data(pixels.pixels().to_vec())),("scale".into(),Value::Real(scale as f64)),("caps".into(),array([caps.top,caps.left,caps.bottom,caps.right])),("resizing".into(),Value::Integer(resizing.into()))]))
}
fn color_record(env:&mut Environment,color:id)->Value{if color==nil{return nil_record();}let cg:id=msg![env;color CGColor];let(r,g,b,a)=cg_color::to_rgba(&env.objc,cg);array([r,g,b,a])}
fn packet(env:&mut Environment,this:id,bounds:CGRect,value:f32,proposed:CGSize,overrides:Option<[CGRect;4]>,track:Option<CGRect>)->Option<Vec<u8>>{
    let changes=env.objc.borrow::<UISliderHostObject>(this).style.order.clone();
    let minimum:f32=msg![env;this minimumValue];let maximum:f32=msg![env;this maximumValue];
    let state:u32=msg![env;this state];let scale:f32=msg![env;this contentScaleFactor];let direction:i32=msg![env;this effectiveUserInterfaceLayoutDirection];
    let tint:id=msg![env;this tintColor];let tint=color_record(env,tint);
    let mut operations=Vec::new();
    for(kind,control_state,tinted)in changes{
        let style=&env.objc.borrow::<UISliderHostObject>(this).style;
        let value=lookup(if tinted{&style.tints[kind]}else{&style.images[kind]},control_state,false);
        let value=if tinted{color_record(env,value)}else{image_record(env,value)};
        operations.push(Value::Dictionary(Dictionary::from_iter([("kind".into(),Value::Integer((kind as u32).into())),("state".into(),Value::Integer(control_state.into())),("tint".into(),Value::Boolean(tinted)),("value".into(),value)])));
    }
    // Preserve original subclasses which provide artwork through getters.
    let class=ObjC::read_isa(this,&env.mem);let base=env.objc.get_known_class("UISlider",&mut env.mem);
    for(kind,name)in [(0u32,"currentMinimumTrackImage"),(1,"currentMaximumTrackImage"),(2,"currentThumbImage")]{
        let selector=env.objc.register_host_selector(name.to_owned(),&mut env.mem);
        if env.objc.class_overrides_method_of_superclass(class,selector,base){let image:id=msg_send(env,(this,selector));let value=image_record(env,image);
            operations.push(Value::Dictionary(Dictionary::from_iter([("kind".into(),Value::Integer(kind.into())),("state".into(),Value::Integer(state.into())),("tint".into(),Value::Boolean(false)),("value".into(),value)])));
        }
    }
    let a:id=msg![env;this minimumValueImage];let b:id=msg![env;this maximumValueImage];let a=image_record(env,a);let b=image_record(env,b);
    let mut r=Dictionary::from_iter([("bounds".into(),rect(bounds)),("minimum".into(),Value::Real(minimum as f64)),("maximum".into(),Value::Real(maximum as f64)),("value".into(),Value::Real(value as f64)),("state".into(),Value::Integer(state.into())),("scale".into(),Value::Real(scale as f64)),("direction".into(),Value::Integer(direction.into())),("tint".into(),tint),("proposed".into(),array([proposed.width,proposed.height])),("operations".into(),Value::Array(operations)),("images".into(),Value::Dictionary(Dictionary::from_iter([("minimumValue".into(),a),("maximumValue".into(),b)])))]);
    if let Some(track)=track{r.insert("trackOverride".into(),rect(track));}
    if let Some([track,thumb,minimum,maximum])=overrides{r.insert("render".into(),Value::Boolean(true));r.insert("trackOverride".into(),rect(track));r.insert("thumbOverride".into(),rect(thumb));r.insert("minimumValueOverride".into(),rect(minimum));r.insert("maximumValueOverride".into(),rect(maximum));}
    let mut bytes=Vec::new();Value::Dictionary(r).to_writer_binary(&mut bytes).ok()?;Some(bytes)
}
fn call(env:&mut Environment,bytes:Vec<u8>)->Option<Value>{
    #[cfg(target_os="ios")]
    {let work=move||unsafe{extern "C"{fn oldnewios_slider_copy(input:*const u8,length:usize,output_length:*mut usize)->*mut std::ffi::c_void;fn oldnewios_control_free(p:*mut std::ffi::c_void);}
        let mut length=0;let p=oldnewios_slider_copy(bytes.as_ptr(),bytes.len(),&mut length);if p.is_null(){return None;}
        let result=Value::from_reader(std::io::Cursor::new(std::slice::from_raw_parts(p.cast::<u8>(),length))).ok();oldnewios_control_free(p);result};
        if env.window.is_some(){env.on_parent_stack_in_coroutine(move|_,_|work())}else{work()}}
    #[cfg(not(target_os="ios"))]
    {let _=(env,bytes);None}
}
pub(super) fn measurement(env:&mut Environment,this:id,bounds:CGRect,value:f32,proposed:CGSize,track:Option<CGRect>)->Option<Value>{
    if env.objc.borrow::<UISliderHostObject>(this).style.native.busy{return None;}
    retain(env,this);env.objc.borrow_mut::<UISliderHostObject>(this).style.native.busy=true;
    let result=(||{let bytes=packet(env,this,bounds,value,proposed,None,track)?;
        if let Some((key,result))=env.objc.borrow::<UISliderHostObject>(this).style.native.measured.as_ref(){if key==&bytes{return Some(result.clone());}}
        let result=call(env,bytes.clone())?;env.objc.borrow_mut::<UISliderHostObject>(this).style.native.measured=Some((bytes,result.clone()));Some(result)})();
    env.objc.borrow_mut::<UISliderHostObject>(this).style.native.busy=false;release(env,this);result
}
pub(super) fn rectangle(value:Option<&Value>,key:&str)->Option<CGRect>{let a=value?.as_dictionary()?.get(key)?.as_array()?;if a.len()!=4{return None;}let mut r=[0.0;4];for(i,v)in a.iter().enumerate(){r[i]=v.as_real()?as f32;}Some(CGRect{origin:CGPoint{x:r[0],y:r[1]},size:CGSize{width:r[2],height:r[3]}})}
pub(super) fn fitting(value:Option<&Value>)->Option<CGSize>{let a=value?.as_dictionary()?.get("fitting")?.as_array()?;if a.len()!=2{return None;}Some(CGSize{width:a[0].as_real()?as f32,height:a[1].as_real()?as f32})}
pub(super) fn render(env:&mut Environment,this:id,bounds:CGRect,geometry:[CGRect;4])->id{
    if bounds.size.width<=0.0||bounds.size.height<=0.0{return nil;}
    if env.objc.borrow::<UISliderHostObject>(this).style.native.busy{return nil;}
    let value:f32=msg![env;this value];
    retain(env,this);env.objc.borrow_mut::<UISliderHostObject>(this).style.native.busy=true;
    let result=(||{let bytes=packet(env,this,bounds,value,CGSize::default(),Some(geometry),None)?;
        if let Some((key,image))=env.objc.borrow::<UISliderHostObject>(this).style.native.rendered.as_ref(){if key==&bytes{return Some(*image);}}
        let result=call(env,bytes.clone())?;let record=result.as_dictionary()?;let pixels=record.get("pixels")?.as_data()?.to_vec();let w=record.get("width")?.as_unsigned_integer()?as u32;let h=record.get("height")?.as_unsigned_integer()?as u32;
        if w==0||h==0||w.checked_mul(h)?.checked_mul(4)?as usize!=pixels.len(){return None;}
        let scale:f32=msg![env;this contentScaleFactor];let cg=cg_image::from_image(env,crate::image::Image::from_pixel_vec(pixels,(w,h)));
        let image:id=msg_class![env;UIImage imageWithCGImage:cg scale:scale orientation:0i32];cg_image::CGImageRelease(env,cg);retain(env,image);
        let old=env.objc.borrow_mut::<UISliderHostObject>(this).style.native.rendered.replace((bytes,image));if let Some((_,old))=old{release(env,old);}Some(image)})();
    let state=&mut env.objc.borrow_mut::<UISliderHostObject>(this).style.native;state.busy=false;if !state.reported{state.reported=true;log!("[HOST-CONTROL] UISlider control={:?} native_snapshot={} bounds={:?} geometry={:?}",this,result.is_some(),bounds,geometry);}
    release(env,this);result.unwrap_or(nil)
}
pub(super) fn dispose(env:&mut Environment,this:id){let cache=std::mem::take(&mut env.objc.borrow_mut::<UISliderHostObject>(this).style.native);if let Some((_,image))=cache.rendered{release(env,image);}}
