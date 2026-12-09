/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use super::*;
use crate::frameworks::opengles;
use crate::gles::GLES;
use crate::objc::{msg_class,ObjC};
const FB:u32=0x8d40;
const RB:u32=0x8d41;
const COLOR:u32=0x8ce0;
const DEPTH:u32=0x8d00;
const STENCIL:u32=0x8d20;
#[derive(Default)]
pub(super) struct Drawable {
    pub width:i32,
    pub height:i32,
    resolve_fb:u32,
    draw_fb:u32,
    color:u32,
    multisample_color:u32,
    depth:u32,
    stencil:u32,
    signature:Option<[u32;7]>,
    pub drawing:bool,
}
fn gl<R>(env:&mut Environment,f:impl FnOnce(&mut dyn GLES)->R)->Option<R> {
    let window=env.window.as_mut()?;
    let mut gles=opengles::sync_context(&mut env.framework_state.opengles,&mut env.objc,window,env.current_thread)?;
    Some(f(gles.as_mut()))
}
pub(super) fn delete(env:&mut Environment,view:id) {
    let context=env.objc.borrow::<GLKViewHostObject>(view).context;
    let old=std::mem::take(&mut env.objc.borrow_mut::<GLKViewHostObject>(view).drawable);
    if context==nil || old.color==0 {return;}
    let previous:id=msg_class![env;EAGLContext currentContext];
    let current:bool=msg_class![env;EAGLContext setCurrentContext:context];
    if current {
        gl(env,|g|unsafe{g.BindRenderbufferOES(RB,old.color);});
        let _:bool=msg![env;context renderbufferStorage:RB fromDrawable:nil];
        gl(env,|g|unsafe{
            for buffer in [old.color,old.multisample_color,old.depth,old.stencil] {
                if buffer!=0 {g.DeleteRenderbuffersOES(1,&buffer);}
            }
            if old.draw_fb!=0 && old.draw_fb!=old.resolve_fb {g.DeleteFramebuffersOES(1,&old.draw_fb);}
            if old.resolve_fb!=0 {g.DeleteFramebuffersOES(1,&old.resolve_fb);}
        });
    }
    let _:bool=msg_class![env;EAGLContext setCurrentContext:previous];
}
pub(super) fn bind(env:&mut Environment,view:id)->bool {
    let h=env.objc.borrow::<GLKViewHostObject>(view);
    let (context,color_format,depth_format,stencil_format,multisample)=
        (h.context,h.drawable_color_format,h.drawable_depth_format,h.drawable_stencil_format,h.drawable_multisample);
    if context==nil {return false;}
    let bounds:CGRect=msg![env;view bounds];
    let scale:crate::frameworks::core_graphics::CGFloat=msg![env;view contentScaleFactor];
    let (width,height)=(bounds.size.width,bounds.size.height);
    if !width.is_finite() || !height.is_finite() || width<=0.0 || height<=0.0 {return false;}
    let signature=[width.to_bits(),height.to_bits(),scale.to_bits(),color_format as u32,
                   depth_format as u32,stencil_format as u32,multisample as u32];
    if env.objc.borrow::<GLKViewHostObject>(view).drawable.signature!=Some(signature) {delete(env,view);}
    let current:bool=msg_class![env;EAGLContext setCurrentContext:context];
    if !current {return false;}
    if env.objc.borrow::<GLKViewHostObject>(view).drawable.resolve_fb==0 {
        let mut objects=Drawable::default();
        if gl(env,|g|unsafe {
            g.GenFramebuffersOES(1,&mut objects.resolve_fb);
            g.GenRenderbuffersOES(1,&mut objects.color);
            g.BindFramebufferOES(FB,objects.resolve_fb);
            g.BindRenderbufferOES(RB,objects.color);
        }).is_none() {return false;}
        let layer:id=msg![env;view layer];
        // These are the exported NSString values, not the C symbol names.
        let key=crate::frameworks::foundation::ns_string::get_static_str(env,"ColorFormat");
        let format=crate::frameworks::foundation::ns_string::get_static_str(env,
            if color_format==1 {"RGB565"}else{"RGBA8"});
        let properties:id=msg_class![env;NSDictionary dictionaryWithObject:format forKey:key];
        ()=msg![env;layer setDrawableProperties:properties];
        let stored:bool=msg![env;context renderbufferStorage:RB fromDrawable:layer];
        // Retain the handles in the view before any failure path cleans them up.
        objects.draw_fb=objects.resolve_fb;
        env.objc.borrow_mut::<GLKViewHostObject>(view).drawable=objects;
        if !stored {delete(env,view);return false;}
        let mut objects=std::mem::take(&mut env.objc.borrow_mut::<GLKViewHostObject>(view).drawable);
        let complete=gl(env,|g|unsafe {
            g.GetRenderbufferParameterivOES(RB,0x8d42,&mut objects.width);
            g.GetRenderbufferParameterivOES(RB,0x8d43,&mut objects.height);
            let mut color_internal_format=0;
            g.GetRenderbufferParameterivOES(RB,0x8d44,&mut color_internal_format);
            g.FramebufferRenderbufferOES(FB,COLOR,RB,objects.color);
            let samples=if multisample==1 && g.is_es2() {4}else{1};
            if samples==4 {
                g.GenFramebuffersOES(1,&mut objects.draw_fb);
                g.BindFramebufferOES(FB,objects.draw_fb);
                g.GenRenderbuffersOES(1,&mut objects.multisample_color);
                g.BindRenderbufferOES(RB,objects.multisample_color);
                g.RenderbufferStorageMultisampleAPPLE(RB,samples,color_internal_format as u32,objects.width,objects.height);
                g.FramebufferRenderbufferOES(FB,COLOR,RB,objects.multisample_color);
            }
            if depth_format!=0 || stencil_format!=0 {
                let internal=if stencil_format!=0 && depth_format!=0 {0x88f0}
                    else if stencil_format!=0 {0x8d48}else if depth_format==24 {0x81a6}else{0x81a5};
                let handle=if depth_format!=0 {&mut objects.depth}else{&mut objects.stencil};
                g.GenRenderbuffersOES(1,handle);g.BindRenderbufferOES(RB,*handle);
                if samples==4 {g.RenderbufferStorageMultisampleAPPLE(RB,samples,internal,objects.width,objects.height);}
                else {g.RenderbufferStorageOES(RB,internal,objects.width,objects.height);}
                if depth_format!=0 {g.FramebufferRenderbufferOES(FB,DEPTH,RB,*handle);}
                if stencil_format!=0 {g.FramebufferRenderbufferOES(FB,STENCIL,RB,*handle);}
            }
            g.CheckFramebufferStatusOES(FB)==0x8cd5
        }).unwrap_or(false);
        objects.signature=Some(signature);
        env.objc.borrow_mut::<GLKViewHostObject>(view).drawable=objects;
        if !complete {log!("GLKView drawable allocation failed framebuffer completeness");delete(env,view);return false;}
    }
    let d=&env.objc.borrow::<GLKViewHostObject>(view).drawable;
    let (framebuffer,w,h)=(d.draw_fb,d.width,d.height);
    gl(env,|g|unsafe{g.BindFramebufferOES(FB,framebuffer);g.Viewport(0,0,w,h);});
    env.framework_state.opengles.set_bound_framebuffer(env.current_thread,framebuffer);
    let factor=env.options.scale_hack.get() as i32;
    env.framework_state.opengles.set_guest_viewport(env.current_thread,(0,0,w/factor,h/factor));
    true
}
pub(super) fn draw_content(env:&mut Environment,view:id,bounds:CGRect) {
    let delegate=env.objc.borrow::<GLKViewHostObject>(view).delegate;
    if delegate==nil {return;}
    if let Some(selector)=env.objc.lookup_selector("glkView:drawInRect:") {
        let responds:bool=msg![env;delegate respondsToSelector:selector];
        if responds {()=msg![env;delegate glkView:view drawInRect:bounds];}
    }
}
pub(super) fn display(env:&mut Environment,view:id)->bool {
    if env.objc.borrow::<GLKViewHostObject>(view).drawable.drawing || !bind(env,view) {return false;}
    retain(env,view);
    env.objc.borrow_mut::<GLKViewHostObject>(view).drawable.drawing=true;
    let context=env.objc.borrow::<GLKViewHostObject>(view).context;
    let bounds:CGRect=msg![env;view bounds];
    let class=ObjC::read_isa(view,&env.mem);
    let base=env.objc.get_known_class("GLKView",&mut env.mem);
    let selector=env.objc.lookup_selector("drawRect:").unwrap();
    if env.objc.class_overrides_method_of_superclass(class,selector,base) {()=msg![env;view drawRect:bounds];}
    else {draw_content(env,view,bounds);}
    let d=&env.objc.borrow::<GLKViewHostObject>(view).drawable;
    let (draw,resolve,color,ms_color)=(d.draw_fb,d.resolve_fb,d.color,d.multisample_color);
    let presented=if context==env.objc.borrow::<GLKViewHostObject>(view).context && color!=0 {
        gl(env,|g|unsafe{
            if ms_color!=0 {
                g.BindFramebufferOES(0x8ca8,draw);g.BindFramebufferOES(0x8ca9,resolve);
                g.ResolveMultisampleFramebufferAPPLE();
            }
            g.BindFramebufferOES(FB,resolve);g.BindRenderbufferOES(RB,color);
        });
        env.framework_state.opengles.set_bound_framebuffer(env.current_thread,resolve);
        msg![env;context presentRenderbuffer:RB]
    } else {false};
    env.objc.borrow_mut::<GLKViewHostObject>(view).drawable.drawing=false;
    release(env,view);
    presented
}
