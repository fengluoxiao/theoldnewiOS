/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Shared layer compositing properties and host image operations.
use super::*;
#[derive(Clone)]
pub(crate) struct Properties{pub filter:id,pub mode:String,pub group_blending:bool,pub group_opacity:bool,pub backdrop:Option<[f32;18]>,pub group:Option<String>}
impl Default for Properties{fn default()->Self{Self{filter:nil,mode:String::new(),group_blending:true,group_opacity:true,backdrop:None,group:None}}}
pub(crate) fn set_backdrop(env:&mut Environment,layer:id,parameters:Option<[f32;18]>){env.objc.borrow_mut::<CALayerHostObject>(layer).effects.backdrop=parameters;}
pub(super) fn clone_model(env:&mut Environment,this:id,source:id)->id{
    if source==nil||source==this{return this;}
    // A copied model must own its ObjC resources independently, while GPU
    // textures, bitmap contexts, parents and animation bookkeeping stay local.
    let mut model=env.objc.borrow::<CALayerHostObject>(source).clone();
    model.superlayer=nil;model.sublayers.clear();model.cg_context=None;model.gles_texture=None;model.background_pattern_gles_texture=None;model.gles_texture_is_up_to_date=false;
    model.animations.clear();model.anonymous_animations.clear();model.layout_active=false;model.needs_display=true;
    for value in [model.contents,model.drawable_properties,model.mask,model.background_pattern_cg_image,model.effects.filter]{retain(env,value);}
    if let Some(p)=model.gradient.as_ref(){super::oldnewios_gradient::retain_properties(env,p);}
    *env.objc.borrow_mut::<CALayerHostObject>(this)=model;this
}
pub(crate) fn dissolve(env:&mut Environment,a:id,b:id,t:f32)->id{
    if a==nil||b==nil{return if t<0.5{a}else{b};}
    let first=crate::frameworks::core_graphics::cg_image::borrow_image(&env.objc,a);let second=crate::frameworks::core_graphics::cg_image::borrow_image(&env.objc,b);
    let(aw,ah)=first.dimensions();let(bw,bh)=second.dimensions();let(w,h)=(bw,bh);
    let Ok(Some((_,_,row)))=super::oldnewios_raster_size::dimensions([0.0;2],[w as f32,h as f32])else{return b;};
    let mut pixels=vec![0u8;row as usize*h as usize];
    #[cfg(target_os="ios")]
    let ok=unsafe{extern "C"{fn oldnewios_image_dissolve(a:*const u8,aw:u32,ah:u32,b:*const u8,bw:u32,bh:u32,t:f32,output:*mut u8,length:usize)->i32;}
        oldnewios_image_dissolve(first.pixels().as_ptr(),aw,ah,second.pixels().as_ptr(),bw,bh,t,pixels.as_mut_ptr(),pixels.len())!=0};
    #[cfg(not(target_os="ios"))]
    let ok={let _=(aw,ah,t,&mut pixels);false};
    if !ok{return b;}
    let image=crate::frameworks::core_graphics::cg_image::from_image(env,crate::image::Image::from_pixel_vec(pixels,(w,h)));autorelease(env,image)
}
pub(super) fn set_filter(env:&mut Environment,this:id,value:id){
    retain(env,value);let class=env.objc.get_known_class("NSString",&mut env.mem);let string:bool=msg![env;value isKindOfClass:class];
    let name:id=if value==nil{nil}else if string{value}else if env.objc.object_has_method_named(&env.mem,value,"type"){msg![env;value type]}else{nil};
    let mode=if name==nil{String::new()}else{to_rust_string(env,name).into_owned()};let mode=if mode=="normalBlendMode"||mode=="sourceOver"{String::new()}else{mode};
    let h=&mut env.objc.borrow_mut::<CALayerHostObject>(this).effects;let old=std::mem::replace(&mut h.filter,value);h.mode=mode;release(env,old);
}
