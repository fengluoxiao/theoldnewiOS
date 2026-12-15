/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! The legacy UIImage effect entry points translate pixels/parameters to
//! modern Core Image, leaving guest effect caches and view composition intact.
use super::*;
use crate::frameworks::core_graphics::cg_color;

fn number(env:&mut Environment,settings:id,name:&str,default:f32)->f32 {
    if !env.objc.object_has_method_named(&env.mem,settings,name){return default;}
    let sel=env.objc.register_host_selector(name.to_owned(),&mut env.mem);
    let value:f32=msg_send(env,(settings,sel));
    if value.is_finite(){value}else{default}
}
fn enabled(env:&mut Environment,settings:id,name:&str)->bool {
    if !env.objc.object_has_method_named(&env.mem,settings,name){return false;}
    let sel=env.objc.register_host_selector(name.to_owned(),&mut env.mem);msg_send(env,(settings,sel))
}
pub(crate) fn parameters(env:&mut Environment,settings:id,tints:bool,blur:bool)->[f32;18]{
    let mut p=[0.0f32;18];
    p[0]=if blur{number(env,settings,"blurRadius",0.0).max(0.0)}else{0.0};
    p[1]=if blur{number(env,settings,"saturationDeltaFactor",1.0)}else{1.0};
    if tints {
        if enabled(env,settings,"usesGrayscaleTintView"){
            p[2]=number(env,settings,"grayscaleTintLevel",0.0);p[3]=number(env,settings,"grayscaleTintAlpha",0.0);
        }
        if enabled(env,settings,"usesColorTintView") && env.objc.object_has_method_named(&env.mem,settings,"colorTint"){
            let color:id=msg![env;settings colorTint];
            if color!=nil {let cg:id=msg![env;color CGColor];let(r,g,b,a)=cg_color::to_rgba(&env.objc,cg);p[4]=r;p[5]=g;p[6]=b;p[7]=a*number(env,settings,"colorTintAlpha",0.0);}
        }
        if enabled(env,settings,"usesDarkeningTintView"){
            p[8]=number(env,settings,"darkeningTintHue",0.0);p[9]=number(env,settings,"darkeningTintSaturation",0.0);
            p[10]=number(env,settings,"darkeningTintBrightness",0.0);p[11]=number(env,settings,"darkeningTintAlpha",0.0);
        }
        if enabled(env,settings,"usesColorBurnTintView") {p[12]=number(env,settings,"colorBurnTintLevel",0.0);p[13]=number(env,settings,"colorBurnTintAlpha",0.0);}
    }
    p
}
pub(super) fn apply(env:&mut Environment,this:id,settings:id,tints:bool,blur:bool,resize:bool)->id {
    if settings==nil{let image=retain(env,this);return autorelease(env,image);}
    let p=parameters(env,settings,tints,blur);
    if p[0]==0.0 && p[1]==1.0 && [p[3],p[7],p[11],p[13]].iter().all(|&a|a<=0.0){let image=retain(env,this);return autorelease(env,image);}
    let size:CGSize=msg![env;this size];let scale:f32=msg![env;this scale];
    // Resizing is explicitly allowed by this API. Preserve point geometry
    // while bounding the effect's pixel canvas, and scale the blur radius
    // through the same factor. Sharp artwork presentation remains independent.
    let scale=if resize{scale.min(1024.0/size.width.max(size.height))}else{scale};
    let cg=super::oldnewios_resizable::raster(env,this,size,scale);
    if cg==nil{return nil;}
    let source=cg_image::borrow_image(&env.objc,cg);
    let(w,h)=source.dimensions();let mut pixels=vec![0u8;source.pixels().len()];
    #[cfg(target_os="ios")]
    let ok=unsafe{
        extern "C"{fn oldnewios_image_effect(input:*const u8,w:u32,h:u32,scale:f32,parameters:*const f32,output:*mut u8,length:usize)->i32;}
        oldnewios_image_effect(source.pixels().as_ptr(),w,h,scale,p.as_ptr(),pixels.as_mut_ptr(),pixels.len())!=0
    };
    #[cfg(not(target_os="ios"))]
    let ok={let _=(&p,scale,&mut pixels);false};
    if !ok{return nil;}
    let result=cg_image::from_image(env,Image::from_pixel_vec(pixels,(w,h)));
    let image:id=msg_class![env;UIImage imageWithCGImage:result scale:scale orientation:0i32];
    CGImageRelease(env,result);
    if image!=nil{let catalog=super::oldnewios_resizable::artwork_catalog(env,this);super::oldnewios_resizable::set_artwork_catalog(env,image,catalog);}
    log!("[IMAGE-EFFECT] {}x{} radius={} saturation={} tints={} resized={}",w,h,p[0],p[1],tints,resize);
    image
}
