/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Alpha masks use reusable GPU targets. No framebuffer readback or CPU raster.
use super::*;

#[derive(Clone, Copy)]
pub(super) struct Target { pub texture: GLuint, pub framebuffer: GLuint }
#[derive(Clone, Copy)]
pub(super) struct Pair { pub content: Target, pub mask: Target, width: i32, height: i32 }
#[derive(Default)]
pub(super) struct State { targets: Vec<Pair>, active: Vec<id> }

unsafe fn destroy(gles: &mut dyn GLES, target: Target) {
    gles.DeleteFramebuffersOES(1, &target.framebuffer);
    gles.DeleteTextures(1, &target.texture);
}
unsafe fn create(gles: &mut dyn GLES, width: i32, height: i32) -> Option<Target> {
    let mut target = Target { texture: 0, framebuffer: 0 };
    gles.GenTextures(1, &mut target.texture);
    gles.BindTexture(gles11::TEXTURE_2D, target.texture);
    gles.TexParameteri(gles11::TEXTURE_2D, gles11::TEXTURE_MIN_FILTER, gles11::LINEAR as _);
    gles.TexParameteri(gles11::TEXTURE_2D, gles11::TEXTURE_MAG_FILTER, gles11::LINEAR as _);
    gles.TexParameteri(gles11::TEXTURE_2D, gles11::TEXTURE_WRAP_S, gles11::CLAMP_TO_EDGE as _);
    gles.TexParameteri(gles11::TEXTURE_2D, gles11::TEXTURE_WRAP_T, gles11::CLAMP_TO_EDGE as _);
    gles.TexImage2D(gles11::TEXTURE_2D, 0, gles11::RGBA as _, width, height, 0,
                    gles11::RGBA, gles11::UNSIGNED_BYTE, std::ptr::null());
    gles.GenFramebuffersOES(1, &mut target.framebuffer);
    gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES, target.framebuffer);
    gles.FramebufferTexture2DOES(gles11::FRAMEBUFFER_OES, gles11::COLOR_ATTACHMENT0_OES,
                               gles11::TEXTURE_2D, target.texture, 0);
    if gles.CheckFramebufferStatusOES(gles11::FRAMEBUFFER_OES) != gles11::FRAMEBUFFER_COMPLETE_OES {
        destroy(gles, target);return None;
    }
    Some(target)
}
pub(super) unsafe fn acquire(state: &mut State, gles: &mut dyn GLES, depth: usize, width: i32, height: i32) -> Option<Pair> {
    if let Some(pair) = state.targets.get(depth) {
        if pair.width == width && pair.height == height { return Some(*pair); }
    }
    let content = create(gles, width, height)?;
    let Some(mask) = create(gles, width, height) else {destroy(gles,content);return None;};
    let pair = Pair { content, mask, width, height };
    if depth < state.targets.len() {
        let old = std::mem::replace(&mut state.targets[depth], pair);
        destroy(gles,old.content);destroy(gles,old.mask);
    } else { state.targets.push(pair); }
    log!("[LAYER-MASK] GPU targets depth={} size={}x{}",depth,width,height);
    Some(pair)
}
pub(super) unsafe fn clear(gles: &mut dyn GLES, target: Target, viewport: &[i32;4], scissor: bool) {
    gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES,target.framebuffer);
    gles.Viewport(0,0,viewport[2],viewport[3]);
    gles.Disable(gles11::SCISSOR_TEST);
    gles.ClearColor(0.0,0.0,0.0,0.0);
    gles.Clear(gles11::COLOR_BUFFER_BIT);
    if scissor {gles.Enable(gles11::SCISSOR_TEST);}
}
// Targets preserve the normal GL bottom-left texture orientation. The two
// full-screen passes use the same UVs, independent of UIKit bitmap row order.
pub(super) unsafe fn quad(gles: &mut dyn GLES, texture: GLuint, square: GLuint, indices: GLuint) {
    quad_with_opacity(gles,texture,square,indices,1.0);
}
pub(super) unsafe fn quad_with_opacity(gles: &mut dyn GLES, texture: GLuint, square: GLuint, indices: GLuint,opacity:f32) {
    gles.MatrixMode(gles11::PROJECTION);gles.PushMatrix();gles.LoadIdentity();
    gles.MatrixMode(gles11::MODELVIEW);gles.PushMatrix();gles.LoadIdentity();
    gles.Translatef(-1.0,-1.0,0.0);gles.Scalef(2.0,2.0,1.0);
    gles.Color4f(opacity,opacity,opacity,opacity);
    gles.Enable(gles11::TEXTURE_2D);gles.BindTexture(gles11::TEXTURE_2D,texture);
    gles.TexEnvi(gles11::TEXTURE_ENV,gles11::TEXTURE_ENV_MODE,gles11::MODULATE as _);
    gles.EnableClientState(gles11::VERTEX_ARRAY);
    gles.EnableClientState(gles11::TEXTURE_COORD_ARRAY);
    gles.BindBuffer(gles11::ARRAY_BUFFER,square);
    gles.VertexPointer(2,gles11::FLOAT,0,std::ptr::null());
    gles.TexCoordPointer(2,gles11::FLOAT,0,std::ptr::null());
    gles.BindBuffer(gles11::ELEMENT_ARRAY_BUFFER,indices);
    gles.DrawElements(gles11::TRIANGLES,6,gles11::UNSIGNED_BYTE,std::ptr::null());
    gles.PopMatrix();gles.MatrixMode(gles11::PROJECTION);gles.PopMatrix();
    gles.MatrixMode(gles11::MODELVIEW);
}
pub(super) unsafe fn composite(
    env: &mut Environment, animation_state: &mut animation::State,
    layer: id, mask: id, transform: Matrix<4>, opacity: CGFloat,
) {
    let state=&mut env.framework_state.core_animation.composition.masks;
    if state.active.contains(&layer) {log!("[LAYER-MASK] cyclic layer graph");return;}
    let depth=state.active.len();state.active.push(layer);
    let (pair,framebuffer,viewport,scissor,square,indices)={
        let window=env.window.as_mut().unwrap();
        let mut gles=window.make_internal_gl_ctx_current();
        let mut framebuffer=0;let mut viewport=[0i32;4];
        gles.GetIntegerv(gles11::FRAMEBUFFER_BINDING_OES,&mut framebuffer);
        gles.GetIntegerv(gles11::VIEWPORT,viewport.as_mut_ptr());
        let scissor=gles.IsEnabled(gles11::SCISSOR_TEST)!=0;
        let pair=if viewport[2]>0&&viewport[3]>0 {
            acquire(&mut env.framework_state.core_animation.composition.masks,gles.as_mut(),depth,viewport[2],viewport[3])
        }else{None};
        let Some(pair)=pair else {
            gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES,framebuffer as _);
            env.framework_state.core_animation.composition.masks.active.pop();
            log!("[LAYER-MASK] GPU target allocation failed");return;
        };
        let misc=env.framework_state.core_animation.composition.misc_gl_objects.as_ref().unwrap();
        clear(gles.as_mut(),pair.content,&viewport,scissor);
        (pair,framebuffer,viewport,scissor,misc.basic_square_buffer,misc.index_buffer)
    };
    super::composite_layer_unmasked(env,animation_state,layer,transform,opacity);
    let host=animation_state.create_presentation_layer(env,layer);
    let mask_transform=<Matrix<4> as From<_>>::from(host.superlayer_to_layer_transform()).multiply(&transform);
    {
        let window=env.window.as_mut().unwrap();let mut gles=window.make_internal_gl_ctx_current();
        clear(gles.as_mut(),pair.mask,&viewport,scissor);
    }
    super::composite_layer_recursive(env,animation_state,mask,mask_transform,1.0);
    {
        let window=env.window.as_mut().unwrap();let mut gles=window.make_internal_gl_ctx_current();
        // Premultiplied color and alpha both receive the mask's coverage.
        gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES,pair.content.framebuffer);
        gles.Viewport(0,0,viewport[2],viewport[3]);
        gles.Enable(gles11::BLEND);gles.BlendFunc(gles11::ZERO,gles11::SRC_ALPHA);
        quad(gles.as_mut(),pair.mask.texture,square,indices);
        gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES,framebuffer as _);
        gles.Viewport(viewport[0],viewport[1],viewport[2],viewport[3]);
        gles.BlendFunc(gles11::ONE,gles11::ONE_MINUS_SRC_ALPHA);
        quad(gles.as_mut(),pair.content.texture,square,indices);
    }
    env.framework_state.core_animation.composition.masks.active.pop();
}
