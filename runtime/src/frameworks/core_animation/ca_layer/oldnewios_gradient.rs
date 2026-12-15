/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Axial gradient layers rasterize through public native Core Graphics. Their
//! resulting contents use the normal layer compositor, masks and transforms.
use super::*;
use crate::frameworks::core_graphics::{cg_color,cg_image};
use crate::objc::msg_super;
#[derive(Clone)]
pub(super) struct Properties{colors:id,locations:id,kind:id,start:CGPoint,end:CGPoint}
impl Default for Properties{fn default()->Self{Self{colors:nil,locations:nil,kind:nil,start:CGPoint{x:0.5,y:0.0},end:CGPoint{x:0.5,y:1.0}}}}
pub(super) fn retain_properties(env:&mut Environment,p:&Properties){retain(env,p.colors);retain(env,p.locations);retain(env,p.kind);}
fn properties(env:&Environment,this:id)->Properties{env.objc.borrow::<CALayerHostObject>(this).gradient.as_deref().cloned().unwrap_or_default()}
fn properties_mut(env:&mut Environment,this:id)->&mut Properties{env.objc.borrow_mut::<CALayerHostObject>(this).gradient.get_or_insert_with(Default::default)}
fn set_object(env:&mut Environment,this:id,key:usize,value:id){
    let value:id=msg![env;value copy];let h=properties_mut(env,this);
    let old=std::mem::replace(match key{0=>&mut h.colors,1=>&mut h.locations,_=>&mut h.kind},value);
    release(env,old);()=msg![env;this setNeedsDisplay];
}
fn display(env:&mut Environment,this:id){
    env.objc.borrow_mut::<CALayerHostObject>(this).needs_display=false;
    let p=properties(env,this);let count:u32=msg![env;(p.colors) count];
    if count==0{()=msg![env;this setContents:nil];return;}
    if p.kind!=nil && ns_string::to_rust_string(env,p.kind)!="axial"{log!("[GRADIENT] unsupported gradient type");return;}
    let bounds:CGRect=msg![env;this bounds];let scale:f32=msg![env;this contentsScale];
    if !scale.is_finite()||scale<=0.0||![p.start.x,p.start.y,p.end.x,p.end.y].iter().all(|v|v.is_finite()){return;}
    let Ok(Some((w,h,row)))=super::oldnewios_raster_size::dimensions([0.0;2],[bounds.size.width*scale,bounds.size.height*scale])else{return;};
    let mut colors=Vec::new();let mut locations=Vec::new();
    retain(env,p.colors);retain(env,p.locations);
    for index in 0..count{
        let color:id=msg![env;(p.colors) objectAtIndex:index];let(r,g,b,a)=cg_color::to_rgba(&env.objc,color);colors.extend([r,g,b,a]);
    }
    let location_count:u32=msg![env;(p.locations) count];
    if p.locations!=nil && location_count!=count{release(env,p.colors);release(env,p.locations);return;}
    for index in 0..location_count{let value:id=msg![env;(p.locations) objectAtIndex:index];let value:f32=msg![env;value floatValue];locations.push(value);}
    release(env,p.colors);release(env,p.locations);
    let mut pixels=vec![0u8;row as usize*h as usize];let points=[p.start.x,p.start.y,p.end.x,p.end.y];
    #[cfg(target_os="ios")]
    let ok=unsafe{
        extern "C"{fn oldnewios_image_gradient(w:u32,h:u32,colors:*const f32,count:u32,locations:*const f32,points:*const f32,output:*mut u8,length:usize)->i32;}
        oldnewios_image_gradient(w,h,colors.as_ptr(),count,if locations.is_empty(){std::ptr::null()}else{locations.as_ptr()},points.as_ptr(),pixels.as_mut_ptr(),pixels.len())!=0
    };
    #[cfg(not(target_os="ios"))]
    let ok={let _=(points,&mut pixels);false};
    if !ok{return;}
    let image=cg_image::from_image(env,crate::image::Image::from_pixel_vec(pixels,(w,h)));
    ()=msg![env;this setContents:image];cg_image::CGImageRelease(env,image);
}
pub(crate) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation CAGradientLayer:CALayer
- (id)initWithLayer:(id)source{super::oldnewios_effects::clone_model(env,this,source)}
- (id)colors{properties(env,this).colors}
- (())setColors:(id)value{set_object(env,this,0,value);}
- (id)locations{properties(env,this).locations}
- (())setLocations:(id)value{set_object(env,this,1,value);}
- (id)type{let kind=properties(env,this).kind;if kind==nil{ns_string::get_static_str(env,"axial")}else{kind}}
- (())setType:(id)value{set_object(env,this,2,value);}
- (CGPoint)startPoint{properties(env,this).start}
- (())setStartPoint:(CGPoint)value{properties_mut(env,this).start=value;()=msg![env;this setNeedsDisplay];}
- (CGPoint)endPoint{properties(env,this).end}
- (())setEndPoint:(CGPoint)value{properties_mut(env,this).end=value;()=msg![env;this setNeedsDisplay];}
- (())setBounds:(CGRect)value{()=msg_super![env;this setBounds:value];()=msg![env;this setNeedsDisplay];}
- (())setContentsScale:(f32)value{()=msg_super![env;this setContentsScale:value];()=msg![env;this setNeedsDisplay];}
- (())display{display(env,this);}
- (())dealloc{if let Some(p)=env.objc.borrow_mut::<CALayerHostObject>(this).gradient.take(){release(env,p.colors);release(env,p.locations);release(env,p.kind);}()=msg_super![env;this dealloc];}
@end
};
pub(crate) const CONSTANTS:crate::dyld::ConstantExports=&[("_kCAGradientLayerAxial",crate::dyld::HostConstant::NSString("axial"))];
