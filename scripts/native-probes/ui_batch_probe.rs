//! Shared container, image presentation and section-header contracts on iOS27.
use crate::{
    abi::CallFromHost,
    frameworks::{
        core_graphics::{cg_bitmap_context, cg_context, cg_image, CGPoint, CGRect, CGSize},
        foundation::ns_string,
        uikit::{ui_geometry::UIEdgeInsets, ui_graphics},
    },
    image::Image,
    objc::{id, msg, msg_class, nil, release},
    Environment,
};
extern "C" {
    fn oldnewios_ci_image_oracle(
        input: *const u8,
        orientation: i32,
        mode: i32,
        legacy: i32,
        width: u32,
        height: u32,
        scale: f32,
        output: *mut u8,
        metadata: *mut f32,
    ) -> i32;
}
fn rectangle(width: f32, height: f32) -> CGRect {
    CGRect {
        origin: CGPoint::default(),
        size: CGSize { width, height },
    }
}
fn images(env: &mut Environment) {
    let mut source = Vec::new();
    for y in 0..4 {
        for x in 0..5 {
            source.extend_from_slice(&[x * 40 + 20, y * 50 + 10, x * 15 + y * 10, 255]);
        }
    }
    let cg = cg_image::from_image(env, Image::from_pixel_vec(source.clone(), (5, 4)));
    let begin = env
        .dyld
        .create_proc_address(
            &mut env.mem,
            &mut env.cpu,
            "_UIGraphicsBeginImageContextWithOptions",
        )
        .unwrap();
    let end = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_UIGraphicsEndImageContext")
        .unwrap();
    for orientation in 0..8i32 {
        for mode in 0..2i32 {
            for scale in [1.0f32, 2.0] {
                let original: id = msg_class![env;UIImage imageWithCGImage:cg scale:1.0f32 orientation:orientation];
                let caps = UIEdgeInsets {
                    top: 1.0,
                    left: 1.0,
                    bottom: 1.0,
                    right: 1.0,
                };
                let image: id =
                    msg![env;original resizableImageWithCapInsets:caps resizingMode:mode];
                assert_ne!(image, nil);
                let stored: UIEdgeInsets = msg![env;image capInsets];
                assert_eq!(stored, caps);
                let factor: f32 = msg![env;image scale];
                assert_eq!(factor, 1.0);
                let view: id = msg_class![env;UIImageView alloc];
                let view: id = msg![env;view initWithImage:image];
                () = msg![env;view setContentScaleFactor:scale];
                for (width, height) in [(11u32, 9u32), (1, 1), (7, 6)] {
                    let size = CGSize {
                        width: width as f32,
                        height: height as f32,
                    };
                    let mut expected = vec![
                        0u8;
                        ((width as f32 * scale) as usize)
                            * ((height as f32 * scale) as usize)
                            * 4
                    ];
                    let mut metadata = [0.0f32; 5];
                    assert_eq!(
                        unsafe {
                            oldnewios_ci_image_oracle(
                                source.as_ptr(),
                                orientation,
                                mode,
                                0,
                                width,
                                height,
                                scale,
                                expected.as_mut_ptr(),
                                metadata.as_mut_ptr(),
                            )
                        },
                        1
                    );
                    () = msg![env;view setBounds:(rectangle(width as f32,height as f32))];
                    () = msg![env;view layoutSubviews];
                    let layer: id = msg![env;view layer];
                    let displayed: id = msg![env;layer contents];
                    assert_ne!(displayed, nil);
                    assert_eq!(cg_image::borrow_image(&env.objc,displayed).pixels(),expected.as_slice(),"UIImageView cap/orientation output differs from UIKit oracle: {orientation}/{mode}/{scale}/{width}x{height}");
                    () = msg![env;view layoutSubviews];
                    let unchanged: id = msg![env;layer contents];
                    assert_eq!(
                        unchanged, displayed,
                        "unchanged layout must reuse the output"
                    );
                    let _: () = begin.call_from_host(env, (size, false, scale));
                    let context = ui_graphics::UIGraphicsGetCurrentContext(env);
                    let ctm = cg_context::CGContextGetCTM(env, context);
                    () = msg![env;image drawInRect:(rectangle(width as f32,height as f32))];
                    assert_eq!(cg_context::CGContextGetCTM(env, context), ctm);
                    let (w, h, data) = cg_bitmap_context::get_data(&env.objc, context);
                    assert_eq!(
                        env.mem.bytes_at(data.cast(), w * h * 4),
                        expected.as_slice(),
                        "UIImage drawInRect transport differs from UIKit oracle"
                    );
                    let _: () = end.call_from_host(env, ());
                }
                release(env, view);
            }
        }
    }
    let original: id = msg_class![env;UIImage imageWithCGImage:cg];
    for (left, top) in [(0i32, 0i32), (1, 0), (0, 1), (1, 1)] {
        let image: id = msg![env;original stretchableImageWithLeftCapWidth:left topCapHeight:top];
        let caps: UIEdgeInsets = msg![env;image capInsets];
        let mut pixels = vec![0u8; 11 * 9 * 4];
        let mut meta = [0.0f32; 5];
        assert_eq!(
            unsafe {
                oldnewios_ci_image_oracle(
                    source.as_ptr(),
                    0,
                    1,
                    1 + left + top * 2,
                    11,
                    9,
                    1.0,
                    pixels.as_mut_ptr(),
                    meta.as_mut_ptr(),
                )
            },
            1
        );
        assert_eq!([caps.top, caps.left, caps.bottom, caps.right], meta[..4]);
    }
    // Explicit alpha/blend must restore the caller's graphics state.
    let _: () = begin.call_from_host(
        env,
        (
            CGSize {
                width: 4.0,
                height: 4.0,
            },
            false,
            1.0f32,
        ),
    );
    let context = ui_graphics::UIGraphicsGetCurrentContext(env);
    let set_alpha = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_CGContextSetAlpha")
        .unwrap();
    let _: () = set_alpha.call_from_host(env, (context, 0.25f32));
    () = msg![env;original drawInRect:(rectangle(2.0,2.0)) blendMode:17i32 alpha:0.5f32];
    cg_context::CGContextSetRGBFillColor(env, context, 1.0, 0.0, 0.0, 1.0);
    cg_context::CGContextFillRect(
        env,
        context,
        CGRect {
            origin: CGPoint { x: 3.0, y: 3.0 },
            size: CGSize {
                width: 1.0,
                height: 1.0,
            },
        },
    );
    let (_, _, data) = cg_bitmap_context::get_data(&env.objc, context);
    let alpha = env.mem.bytes_at(data.cast(), 64)[63];
    assert!(
        (62..=65).contains(&alpha),
        "UIImage draw leaked its alpha: {alpha}"
    );
    let _: () = end.call_from_host(env, ());
    cg_image::CGImageRelease(env, cg);
}
fn containers(env: &mut Environment) {
    let root: id = msg_class![env;UIViewController new];
    let nav: id = msg_class![env;UINavigationController alloc];
    let nav: id = msg![env;nav initWithRootViewController:root];
    let view: id = msg![env;nav view];
    () = msg![env;view setFrame:(rectangle(320.0,480.0))];
    let palette: id = msg![env;nav paletteForEdge:4u32 size:(CGSize{width:320.0,height:44.0})];
    let found: id = msg![env;nav existingPaletteForEdge:4u32];
    assert_eq!(found, palette);
    () = msg![env;nav attachPalette:palette isPinned:true];
    let parent: id = msg![env;palette superview];
    assert_eq!(parent, view);
    let frame: CGRect = msg![env;palette frame];
    assert_eq!((frame.origin.y, frame.size.height), (436.0, 44.0));
    () = msg![env;palette setAlpha:0.4f32];
    () = msg![env;palette setHidden:true];
    () = msg![env;palette setHidden:false];
    let alpha: f32 = msg![env;palette alpha];
    assert_eq!(alpha, 0.4);
    () = msg![env;nav detachPalette:palette];
    let parent: id = msg![env;palette superview];
    assert_eq!(parent, nil);
    () = msg![env;nav attachPalette:palette isPinned:false];
    let attached: bool = msg![env;palette isAttached];
    assert!(attached);
    let pinned: bool = msg![env;palette isPinned];
    assert!(!pinned);
    release(env, nav);
    release(env, root);
    let header: id = msg_class![env;UITableViewHeaderFooterView alloc];
    let header: id = msg![env;header initWithReuseIdentifier:nil];
    let label: id = msg![env;header textLabel];
    let title =
        ns_string::get_static_str(env, "A shared section title that wraps over several lines");
    () = msg![env;label setText:title];
    () = msg![env;label setNumberOfLines:0i32];
    let wide: CGSize = msg![env;header sizeThatFits:(CGSize{width:320.0,height:0.0})];
    let narrow: CGSize = msg![env;header sizeThatFits:(CGSize{width:80.0,height:0.0})];
    assert!(
        wide.height > 0.0 && narrow.height > wide.height,
        "header must measure actual label lines"
    );
    () = msg![env;header setFloating:true];
    let floating: bool = msg![env;header floating];
    assert!(floating);
    () = msg![env;header setMaxTitleWidth:50.0f32];
    let limited: CGSize = msg![env;header sizeThatFits:(CGSize{width:320.0,height:0.0})];
    assert!(limited.height >= narrow.height);
    release(env, header);
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env;NSAutoreleasePool new];
    images(env);
    containers(env);
    release(env, pool);
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-UI-BATCH] native UIKit pixel oracle, tile/stretch/8 orientations/resize/cache, draw state, navigation palettes and header measurement passed");
}
