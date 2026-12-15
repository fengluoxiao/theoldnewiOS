/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Isolate only effect-bearing groups. Blend formulas and live Gaussian
//! sampling use public host Quartz/CoreImage; normal layers keep the GPU path.
use super::*;
use super::oldnewios_masks as targets;
use crate::frameworks::core_animation::ca_layer::oldnewios_effects::Properties;
use std::{collections::{HashMap,HashSet},ffi::CString};
struct Active{layer:id,backdrop:Option<GLuint>,isolated_opacity:bool,defer_children:bool}
#[derive(Default)]
pub(super) struct State{targets:targets::State,active:Vec<Active>,inherited:Vec<String>,groups:HashMap<String,Vec<u8>>,reported:HashSet<String>}
pub(super) fn begin_frame(env:&mut Environment){env.framework_state.core_animation.composition.effects.groups.clear();}
pub(super) fn active(env:&Environment,layer:id)->bool{env.framework_state.core_animation.composition.effects.active.iter().any(|v|v.layer==layer)}
pub(super) fn defer_children(env:&Environment,layer:id)->bool{env.framework_state.core_animation.composition.effects.active.last().is_some_and(|v|v.layer==layer&&v.defer_children)}
pub(super) fn own_opacity(env:&Environment,layer:id,value:f32)->f32{if env.framework_state.core_animation.composition.effects.active.last().is_some_and(|v|v.layer==layer&&v.isolated_opacity){1.0}else{value}}
pub(super) fn properties(env:&Environment,layer:id)->Properties{
    let mut p=env.objc.borrow::<CALayerHostObject>(layer).effects.clone();
    if p.mode.is_empty(){if let Some(mode)=env.framework_state.core_animation.composition.effects.inherited.last(){p.mode=mode.clone();p.group_blending=false;}}
    p
}
pub(super) unsafe fn draw_backdrop(env:&mut Environment,layer:id,host:&CALayerHostObject,transform:Matrix<4>){
    let Some(texture)=env.framework_state.core_animation.composition.effects.active.last().filter(|v|v.layer==layer).and_then(|v|v.backdrop)else{return;};
    let mut gles=env.window.as_mut().unwrap().make_internal_gl_ctx_current();
    let mut projection=[0f32;16];gles.GetFloatv(gles11::PROJECTION_MATRIX,projection.as_mut_ptr());
    let projection=Matrix::from_columns(std::array::from_fn(|i|std::array::from_fn(|j|projection[i*4+j])));
    let matrix=Matrix::<4>::from(&Matrix::scale_2d(host.bounds.size.width,host.bounds.size.height)).multiply(&Matrix::translate_3d(host.bounds.origin.x,host.bounds.origin.y,0.0)).multiply(&transform);
    let clip=matrix.multiply(&projection);let mut uv=[0f32;8];
    for(i,point)in BASIC_SQUARE_POINTS.chunks_exact(2).enumerate(){let p=clip.transform([point[0],point[1],0.0,1.0]);uv[i*2]=(p[0]/p[3]+1.0)*0.5;uv[i*2+1]=(p[1]/p[3]+1.0)*0.5;}
    gles.MatrixMode(gles11::MODELVIEW);load_matrix(gles.as_mut(),matrix);
    gles.Enable(gles11::BLEND);gles.BlendFunc(gles11::ONE,gles11::ONE_MINUS_SRC_ALPHA);gles.Color4f(1.0,1.0,1.0,1.0);
    gles.Enable(gles11::TEXTURE_2D);gles.BindTexture(gles11::TEXTURE_2D,texture);
    gles.BindBuffer(gles11::ARRAY_BUFFER,0);gles.EnableClientState(gles11::VERTEX_ARRAY);gles.EnableClientState(gles11::TEXTURE_COORD_ARRAY);
    gles.VertexPointer(2,gles11::FLOAT,0,BASIC_SQUARE_POINTS.as_ptr().cast());gles.TexCoordPointer(2,gles11::FLOAT,0,uv.as_ptr().cast());
    gles.DrawElements(gles11::TRIANGLES,6,gles11::UNSIGNED_BYTE,std::ptr::null());
}
unsafe fn read(gles:&mut dyn GLES,viewport:[i32;4])->Vec<u8>{let mut pixels=vec![0u8;viewport[2]as usize*viewport[3]as usize*4];let mut alignment=0;gles.GetIntegerv(gles11::PACK_ALIGNMENT,&mut alignment);gles.PixelStorei(gles11::PACK_ALIGNMENT,1);gles.ReadPixels(viewport[0],viewport[1],viewport[2],viewport[3],gles11::RGBA,gles11::UNSIGNED_BYTE,pixels.as_mut_ptr().cast());gles.PixelStorei(gles11::PACK_ALIGNMENT,alignment);pixels}
unsafe fn upload(gles:&mut dyn GLES,texture:GLuint,viewport:[i32;4],pixels:&[u8]){let mut alignment=0;gles.GetIntegerv(gles11::UNPACK_ALIGNMENT,&mut alignment);gles.PixelStorei(gles11::UNPACK_ALIGNMENT,1);gles.BindTexture(gles11::TEXTURE_2D,texture);gles.TexSubImage2D(gles11::TEXTURE_2D,0,0,0,viewport[2],viewport[3],gles11::RGBA,gles11::UNSIGNED_BYTE,pixels.as_ptr().cast());gles.PixelStorei(gles11::UNPACK_ALIGNMENT,alignment);}
pub(super) unsafe fn composite(env:&mut Environment,animation:&mut animation::State,layer:id,transform:Matrix<4>,opacity:f32,p:Properties){
    let host=animation.create_presentation_layer(env,layer);if host.hidden||host.opacity<=0.0{return;}
    if p.mode.is_empty()&&p.backdrop.is_none(){group_opacity(env,animation,layer,transform,opacity*host.opacity);return;}
    let depth=env.framework_state.core_animation.composition.effects.active.len();
    let(framebuffer,viewport,scissor,pair,mut background,square,indices)={
        let mut gles=env.window.as_mut().unwrap().make_internal_gl_ctx_current();let mut framebuffer=0;let mut viewport=[0i32;4];
        gles.GetIntegerv(gles11::FRAMEBUFFER_BINDING_OES,&mut framebuffer);gles.GetIntegerv(gles11::VIEWPORT,viewport.as_mut_ptr());
        if viewport[2]<=0||viewport[3]<=0{return;}
        let Some(size)=(viewport[2]as usize).checked_mul(viewport[3]as usize).and_then(|v|v.checked_mul(4))else{return;};if size>256*1024*1024{return;}
        let background=read(gles.as_mut(),viewport);let scissor=gles.IsEnabled(gles11::SCISSOR_TEST)!=0;
        let pair=targets::acquire(&mut env.framework_state.core_animation.composition.effects.targets,gles.as_mut(),depth,viewport[2],viewport[3]);
        let Some(pair)=pair else{gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES,framebuffer as _);return;};
        let misc=env.framework_state.core_animation.composition.misc_gl_objects.as_ref().unwrap();
        (framebuffer,viewport,scissor,pair,background,misc.basic_square_buffer,misc.index_buffer)
    };
    let mut backdrop=None;
    if let Some(parameters)=p.backdrop{
        let input=if let Some(group)=p.group.as_ref(){env.framework_state.core_animation.composition.effects.groups.entry(group.clone()).or_insert_with(||background.clone()).clone()}else{background.clone()};
        let screen:id=msg_class![env;UIScreen mainScreen];let bounds:CGRect=msg![env;screen bounds];let scale=viewport[2]as f32/bounds.size.width;
        let mut output=vec![0u8;input.len()];
        #[cfg(target_os="ios")]
        let ok={extern "C"{fn oldnewios_image_effect(input:*const u8,w:u32,h:u32,scale:f32,parameters:*const f32,output:*mut u8,length:usize)->i32;}
            oldnewios_image_effect(input.as_ptr(),viewport[2]as _,viewport[3]as _,scale,parameters.as_ptr(),output.as_mut_ptr(),output.len())!=0};
        #[cfg(not(target_os="ios"))]
        let ok={let _=(input,parameters,scale,&mut output);false};
        if ok{let mut gles=env.window.as_mut().unwrap().make_internal_gl_ctx_current();upload(gles.as_mut(),pair.mask.texture,viewport,&output);backdrop=Some(pair.mask.texture);}
    }
    let deferred=!p.group_blending&&!p.mode.is_empty();let isolated=p.group_opacity&&!deferred;
    env.framework_state.core_animation.composition.effects.active.push(Active{layer,backdrop,isolated_opacity:isolated,defer_children:deferred});
    {let mut gles=env.window.as_mut().unwrap().make_internal_gl_ctx_current();targets::clear(gles.as_mut(),pair.content,&viewport,scissor);}
    super::composite_layer_recursive(env,animation,layer,transform,if isolated{1.0}else{opacity});
    let source={let mut gles=env.window.as_mut().unwrap().make_internal_gl_ctx_current();read(gles.as_mut(),[0,0,viewport[2],viewport[3]])};
    let mut output=vec![0u8;background.len()];let mode=CString::new(p.mode.clone()).unwrap_or_default();
    #[cfg(target_os="ios")]
    let ok={extern "C"{fn oldnewios_layer_blend(source:*const u8,destination:*const u8,w:u32,h:u32,mode:*const std::ffi::c_char,opacity:f32,output:*mut u8,length:usize)->i32;}
        oldnewios_layer_blend(source.as_ptr(),background.as_ptr(),viewport[2]as _,viewport[3]as _,mode.as_ptr(),if isolated{opacity*host.opacity}else{1.0},output.as_mut_ptr(),output.len())!=0};
    #[cfg(not(target_os="ios"))]
    let ok={let _=(&source,&mut background,mode,&mut output);false};
    let mut gles=env.window.as_mut().unwrap().make_internal_gl_ctx_current();gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES,framebuffer as _);gles.Viewport(viewport[0],viewport[1],viewport[2],viewport[3]);
    if ok{upload(gles.as_mut(),pair.mask.texture,viewport,&output);gles.Disable(gles11::BLEND);targets::quad(gles.as_mut(),pair.mask.texture,square,indices);}
    else{gles.Enable(gles11::BLEND);gles.BlendFunc(gles11::ONE,gles11::ONE_MINUS_SRC_ALPHA);targets::quad(gles.as_mut(),pair.content.texture,square,indices);}
    if scissor{gles.Enable(gles11::SCISSOR_TEST);}else{gles.Disable(gles11::SCISSOR_TEST);}drop(gles);
    let state=&mut env.framework_state.core_animation.composition.effects;state.active.pop();
    if !ok&&state.reported.insert(p.mode.clone()){log!("[LAYER-EFFECT] native blend unavailable: {:?}",p.mode);}
    if deferred{
        let cumulative=<Matrix<4>as From<_>>::from(host.superlayer_to_layer_transform()).multiply(&transform);
        env.framework_state.core_animation.composition.effects.inherited.push(p.mode);
        super::composite_sublayers(env,animation,layer,&host,cumulative,opacity*host.opacity);
        env.framework_state.core_animation.composition.effects.inherited.pop();
    }
}
unsafe fn group_opacity(env:&mut Environment,animation:&mut animation::State,layer:id,transform:Matrix<4>,opacity:f32){
    let depth=env.framework_state.core_animation.composition.effects.active.len();
    let(framebuffer,viewport,scissor,pair,square,indices)={
        let mut gles=env.window.as_mut().unwrap().make_internal_gl_ctx_current();let mut framebuffer=0;let mut viewport=[0i32;4];
        gles.GetIntegerv(gles11::FRAMEBUFFER_BINDING_OES,&mut framebuffer);gles.GetIntegerv(gles11::VIEWPORT,viewport.as_mut_ptr());
        if viewport[2]<=0||viewport[3]<=0{return;}
        let scissor=gles.IsEnabled(gles11::SCISSOR_TEST)!=0;
        let pair=targets::acquire(&mut env.framework_state.core_animation.composition.effects.targets,gles.as_mut(),depth,viewport[2],viewport[3]);
        let Some(pair)=pair else{gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES,framebuffer as _);return;};
        targets::clear(gles.as_mut(),pair.content,&viewport,scissor);let misc=env.framework_state.core_animation.composition.misc_gl_objects.as_ref().unwrap();
        (framebuffer,viewport,scissor,pair,misc.basic_square_buffer,misc.index_buffer)
    };
    env.framework_state.core_animation.composition.effects.active.push(Active{layer,backdrop:None,isolated_opacity:true,defer_children:false});
    super::composite_layer_recursive(env,animation,layer,transform,1.0);
    let mut gles=env.window.as_mut().unwrap().make_internal_gl_ctx_current();gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES,framebuffer as _);gles.Viewport(viewport[0],viewport[1],viewport[2],viewport[3]);
    gles.Enable(gles11::BLEND);gles.BlendFunc(gles11::ONE,gles11::ONE_MINUS_SRC_ALPHA);targets::quad_with_opacity(gles.as_mut(),pair.content.texture,square,indices,opacity);
    if scissor{gles.Enable(gles11::SCISSOR_TEST);}else{gles.Disable(gles11::SCISSOR_TEST);}drop(gles);env.framework_state.core_animation.composition.effects.active.pop();
}
