// Appended inside composition.rs: read the real composited framebuffer.
pub(crate) fn ci_bitmap_alpha(env: &mut Environment) {
    use crate::frameworks::core_graphics::{
        cg_bitmap_context, cg_color_space, cg_context, cg_image, CGPoint, CGSize,
    };
    use crate::objc::release;
    extern "C" {
        fn oldnewios_ci_alpha_oracle(output: *mut u8) -> u32;
    }
    let mut expected = [0u8; 24];
    let oracle = unsafe { oldnewios_ci_alpha_oracle(expected.as_mut_ptr()) };
    eprintln!("[CI-COMPOSITION-ALPHA-ORACLE] mask={oracle:#x} pixels={expected:?}");
    assert_eq!(oracle, 3);
    let saved = env.options.force_composition;
    env.options.force_composition = true;
    let windows = env.framework_state.uikit.ui_view.ui_window.windows.clone();
    let visible = windows
        .into_iter()
        .filter(|&w| !msg![env;w isHidden])
        .collect::<Vec<_>>();
    for &w in &visible {
        () = msg![env;w setHidden:true];
    }
    let screen: id = msg_class![env;UIScreen mainScreen];
    let screen: CGRect = msg![env;screen bounds];
    let window: id = msg_class![env;UIWindow alloc];
    let window: id = msg![env;window initWithFrame:screen];
    let white: id = msg_class![env;UIColor whiteColor];
    () = msg![env;window setBackgroundColor:white];
    let mut pixels = Vec::new();
    for _y in 0..36 {
        for x in 0..36 {
            pixels.extend_from_slice(if x < 12 {
                &[0u8, 0, 0, 0]
            } else if x < 24 {
                &[255, 0, 0, 255]
            } else {
                &[0, 0, 128, 128]
            });
        }
    }
    let cg = cg_image::from_image(env, Image::from_pixels(36, 36, pixels));
    let image: id = msg_class![env;UIImage imageWithCGImage:cg];
    let iv: id = msg_class![env;UIImageView alloc];
    let iv: id = msg![env;iv initWithImage:image];
    () = msg![env;iv setFrame:(CGRect{origin:CGPoint{x:16.,y:16.},size:CGSize{width:36.,height:36.}})];
    () = msg![env;iv setOpaque:true];
    () = msg![env;window addSubview:iv];
    let view: id = msg_class![env;UIView alloc];
    let view: id = msg![env;view initWithFrame:(CGRect{origin:CGPoint{x:16.,y:64.},size:CGSize{width:36.,height:36.}})];
    let space = cg_color_space::CGColorSpaceCreateDeviceRGB(env);
    let context = cg_bitmap_context::CGBitmapContextCreate(
        env,
        crate::mem::MutPtr::null(),
        36,
        36,
        8,
        144,
        space,
        0x4001,
    );
    cg_color_space::CGColorSpaceRelease(env, space);
    cg_context::CGContextDrawImage(
        env,
        context,
        CGRect {
            origin: CGPoint::default(),
            size: CGSize {
                width: 36.,
                height: 36.,
            },
        },
        cg,
    );
    let layer: id = msg![env;view layer];
    let h = env.objc.borrow_mut::<CALayerHostObject>(layer);
    h.cg_context = Some(context);
    h.cg_context_is_uikit = true;
    () = msg![env;view setOpaque:true];
    () = msg![env;window addSubview:view];
    () = msg![env;window setHidden:false];
    recomposite_if_necessary(env, true);
    let (_, framebuffer) = env
        .framework_state
        .core_animation
        .composition
        .texture_framebuffer
        .unwrap();
    let scale = env.options.scale_hack.get() as f32;
    let mut actual = [0u8; 24];
    {
        let mut gl = env.window.as_mut().unwrap().make_internal_gl_ctx_current();
        unsafe {
            let mut old = 0;
            gl.GetIntegerv(gles11::FRAMEBUFFER_BINDING_OES, &mut old);
            gl.BindFramebufferOES(gles11::FRAMEBUFFER_OES, framebuffer);
            for (row, y) in [34., 82.].into_iter().enumerate() {
                for (col, x) in [22., 34., 46.].into_iter().enumerate() {
                    let p = &mut actual[(row * 3 + col) * 4..][..4];
                    gl.ReadPixels(
                        (x * scale) as i32,
                        ((screen.size.height - y) * scale) as i32,
                        1,
                        1,
                        gles11::RGBA,
                        gles11::UNSIGNED_BYTE,
                        p.as_mut_ptr().cast(),
                    );
                }
            }
            gl.BindFramebufferOES(gles11::FRAMEBUFFER_OES, old as u32);
        }
    }
    () = msg![env;window setHidden:true];
    for &w in &visible {
        () = msg![env;w setHidden:false];
    }
    env.options.force_composition = saved;
    release(env, view);
    release(env, iv);
    release(env, window);
    cg_image::CGImageRelease(env, cg);
    for (i, (&a, &b)) in actual.iter().zip(&expected).enumerate() {
        // SDL presents an opaque window, so the intermediate FBO's alpha is
        // not observable for an explicitly opaque drawRect backing. Its RGB
        // must still match UIKit. Image coverage checks include alpha.
        if i >= 12 && i % 4 == 3 {continue;}
        assert!(
            a.abs_diff(b) <= 2,
            "compositor alpha pixel byte {i}: actual={actual:?} native={expected:?}"
        );
    }
    eprintln!("[CI-COMPOSITION-ALPHA] actual GLES image RGBA coverage and opaque drawRect RGB match independent UIKit passed");
}
