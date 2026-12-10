//! Exercise exported image-context ABI, real bitmap rows and nested ownership.
use crate::{
    abi::CallFromHost,
    frameworks::{
        core_graphics::{cg_bitmap_context as bitmap, cg_context, CGPoint, CGRect, CGSize},
        uikit::ui_graphics,
    },
    objc::{id, msg, msg_class, nil, release},
    Environment,
};

pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let begin = env
        .dyld
        .create_proc_address(
            &mut env.mem,
            &mut env.cpu,
            "_UIGraphicsBeginImageContextWithOptions",
        )
        .unwrap();
    let get = env
        .dyld
        .create_proc_address(
            &mut env.mem,
            &mut env.cpu,
            "_UIGraphicsGetImageFromCurrentImageContext",
        )
        .unwrap();
    let end = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_UIGraphicsEndImageContext")
        .unwrap();
    let previous = ui_graphics::UIGraphicsGetCurrentContext(env);
    let size = CGSize {
        width: 12.0,
        height: 8.0,
    };
    let _: () = begin.call_from_host(env, (size, false, 1.0f32));
    let outer = ui_graphics::UIGraphicsGetCurrentContext(env);
    assert_ne!(outer, nil);
    assert_ne!(outer, previous);
    for (scale, opaque) in [(1.0f32, false), (2.0, false), (2.0, true), (0.0, false)] {
        let _: () = begin.call_from_host(env, (size, opaque, scale));
        let ctx = ui_graphics::UIGraphicsGetCurrentContext(env);
        assert_ne!(ctx, outer);
        let actual_scale = if scale == 0.0 {
            let screen: id = msg_class![env; UIScreen mainScreen];
            msg![env; screen scale]
        } else {
            scale
        };
        let (w, h, data) = bitmap::get_data(&env.objc, ctx);
        assert_eq!(w, (12.0 * actual_scale).ceil() as u32);
        assert_eq!(h, (8.0 * actual_scale).ceil() as u32);
        let ctm = cg_context::CGContextGetCTM(env, ctx);
        let top = ctm.apply_to_point(CGPoint { x: 0.0, y: 0.0 });
        let bottom = ctm.apply_to_point(CGPoint { x: 12.0, y: 8.0 });
        assert_eq!({ top.y }, h as f32);
        assert_eq!({ bottom.y }, 0.0);
        assert_eq!({ bottom.x }, w as f32);
        cg_context::CGContextSetRGBFillColor(env, ctx, 1.0, 0.0, 0.0, 1.0);
        cg_context::CGContextFillRect(
            env,
            ctx,
            CGRect {
                origin: CGPoint { x: 0.0, y: 0.0 },
                size: CGSize {
                    width: 2.0,
                    height: 1.0,
                },
            },
        );
        let bytes = env.mem.bytes_at(data.cast(), w * h * 4);
        assert_eq!(
            &bytes[..3],
            &[255, 0, 0],
            "UIKit top row must be first in storage"
        );
        let alpha = bytes[((h - 1) * w * 4 + 3) as usize];
        // Skipped alpha is ignored in the opaque format. Transparent contexts
        // must start clear; extraction must preserve their alpha and scale.
        if !opaque {
            assert_eq!(alpha, 0);
        }
        let image: id = get.call_from_host(env, ());
        assert_ne!(image, nil);
        let cg_image: id = msg![env; image CGImage];
        let pixels =
            crate::frameworks::core_graphics::cg_image::borrow_image(&env.objc, cg_image).pixels();
        assert_eq!(&pixels[..4], &[255, 0, 0, 255]);
        assert_eq!(
            pixels[((h - 1) * w * 4 + 3) as usize],
            if opaque { 255 } else { 0 }
        );
        let logical: CGSize = msg![env; image size];
        let image_scale: f32 = msg![env; image scale];
        assert_eq!({ logical.width }, 12.0);
        assert_eq!({ logical.height }, 8.0);
        assert_eq!(image_scale, actual_scale);
        assert_eq!(ui_graphics::UIGraphicsGetCurrentContext(env), ctx);
        let _: () = end.call_from_host(env, ());
        assert_eq!(ui_graphics::UIGraphicsGetCurrentContext(env), outer);
    }
    let _: () = end.call_from_host(env, ());
    assert_eq!(ui_graphics::UIGraphicsGetCurrentContext(env), previous);
    release(env, pool);
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-IMAGE-CONTEXT-TEST] exported CGSize/scale ABI, owned RGBA contexts, top-left pixel rows, transparent/opaque images, scale metadata and nested restoration passed");
}
