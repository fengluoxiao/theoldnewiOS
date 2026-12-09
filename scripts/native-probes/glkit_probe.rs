//! Standalone synthetic GLKit API test in the real iOS27 host, before guest entry.
//! Run in a separate process; these frames never count as a game receipt.
use crate::{Environment,cpu::Cpu,frameworks::core_graphics::{CGPoint,CGRect,CGSize},
    objc::{id,msg,msg_class,release},frameworks::foundation::NSInteger};
use std::sync::atomic::{AtomicU32,Ordering};
static UPDATES:AtomicU32=AtomicU32::new(0);
static DRAWS:AtomicU32=AtomicU32::new(0);
pub fn update() {UPDATES.fetch_add(1,Ordering::Relaxed);}
pub fn draw(env:&mut Environment) {
    crate::frameworks::gl_kit::ci_clear(env);
    DRAWS.fetch_add(1,Ordering::Relaxed);
}
fn verify_pixel(env:&mut Environment) {
    let pixel=crate::frameworks::gl_kit::ci_pixel(env);
    assert!((45..=57).contains(&pixel[0]) && (147..=159).contains(&pixel[1]) && pixel[2]>=220 && pixel[3]==255,
            "GLKit draw/resolve pixel mismatch: {:?}",pixel);
}
fn verify_color_storage(env:&mut Environment,expected_format:i32,expected_bits:[i32;4]) {
    let mut gl=crate::frameworks::opengles::sync_context(&mut env.framework_state.opengles,
        &mut env.objc,env.window.as_mut().unwrap(),env.current_thread).unwrap();
    unsafe {
        assert_eq!(gl.GetError(),0,"EAGL color allocation or MSAA resolve error");
        let mut actual=0;
        gl.GetRenderbufferParameterivOES(0x8d41,0x8d44,&mut actual);
        assert_eq!(actual,expected_format,"actual native EAGL internal format");
        for (parameter,bits) in [0x8d50,0x8d51,0x8d52,0x8d53].into_iter().zip(expected_bits) {
            gl.GetRenderbufferParameterivOES(0x8d41,parameter,&mut actual);
            assert_eq!(actual,bits,"actual native EAGL component width {parameter:#x}");
        }
        assert_eq!(gl.GetError(),0,"EAGL color format queries");
    }
}
pub fn run(env:&mut Environment) {
    let regs=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    let pool:id=msg_class![env;NSAutoreleasePool new];
    let previous:id=msg_class![env;EAGLContext currentContext];
    let rect=CGRect{origin:CGPoint{x:0.,y:0.},size:CGSize{width:32.,height:24.}};
    let window:id=msg_class![env;UIWindow alloc];let window:id=msg![env;window initWithFrame:rect];
    let controller:id=msg_class![env;OldNewiOSGLKitProbeController new];
    let view:id=msg_class![env;GLKView alloc];let view:id=msg![env;view initWithFrame:rect];
    let context:id=msg_class![env;EAGLContext alloc];let context:id=msg![env;context initWithAPI:2u32];
    assert!(!context.is_null());
    ()=msg![env;view setContext:context];()=msg![env;controller setView:view];
    ()=msg![env;window setRootViewController:controller];()=msg![env;window makeKeyAndVisible];
    UPDATES.store(0,Ordering::Relaxed);DRAWS.store(0,Ordering::Relaxed);
    crate::frameworks::gl_kit::pump(env);
    assert_eq!(UPDATES.load(Ordering::Relaxed),1);assert_eq!(DRAWS.load(Ordering::Relaxed),1);
    verify_pixel(env);
    ()=msg![env;controller setPaused:true];crate::frameworks::gl_kit::pump(env);
    assert_eq!(UPDATES.load(Ordering::Relaxed),1);
    ()=msg![env;controller setPaused:false];crate::frameworks::gl_kit::pump(env);
    assert_eq!(UPDATES.load(Ordering::Relaxed),2);assert_eq!(DRAWS.load(Ordering::Relaxed),2);
    let frames:NSInteger=msg![env;controller framesDisplayed];assert_eq!(frames,2);
    let rect=CGRect{origin:CGPoint{x:0.,y:0.},size:CGSize{width:48.,height:16.}};
    // The window may rotate its root view for the fixture's landscape
    // orientation. Drawable size follows local bounds, not transformed frame.
    ()=msg![env;view setBounds:rect];()=msg![env;view setContentScaleFactor:2.0f32];
    ()=msg![env;view setDrawableDepthFormat:24i32];()=msg![env;view setDrawableStencilFormat:8i32];
    ()=msg![env;view setDrawableMultisample:1i32];
    ()=msg![env;view display];
    let width:NSInteger=msg![env;view drawableWidth];let height:NSInteger=msg![env;view drawableHeight];
    assert_eq!((width,height),(96,32));verify_pixel(env);
    ()=msg![env;view deleteDrawable];()=msg![env;view display];verify_pixel(env);
    crate::frameworks::opengles::ci_verify_readback(env);
    // Verify the real format, component widths and pixels, with and without
    // MSAA. A clear-only RGBA8 test cannot detect a forced-format mismatch.
    for (format,internal,bits) in [(1i32,0x8d62,[5,6,5,0]),(0,0x8058,[8,8,8,8])] {
        ()=msg![env;view setDrawableColorFormat:format];
        for samples in [0i32,1] {
            ()=msg![env;view setDrawableMultisample:samples];
            ()=msg![env;view display];verify_pixel(env);
            verify_color_storage(env,internal,bits);
        }
    }
    ()=msg![env;window setHidden:true];()=msg![env;window setRootViewController:(crate::objc::nil)];
    release(env,window);release(env,controller);release(env,view);release(env,context);release(env,pool);
    let _:bool=msg_class![env;EAGLContext setCurrentContext:previous];
    env.cpu.regs_mut().copy_from_slice(&regs);env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-GLKIT-TEST] iOS27 framebuffer pixels, update/draw order, pause/resume, scale/resize, depth/stencil, MSAA resolve and drawable recreation passed");
    eprintln!("[CI-EAGL-FORMAT-TEST] native iOS27 RGB565 and RGBA8 component widths, pixels and matching MSAA resolve passed");
}
