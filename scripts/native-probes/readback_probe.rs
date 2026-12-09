// CI-only native GL verification. App/game success is not inferred here.
pub(crate) fn ci_verify_readback(env: &mut Environment) {
    let context: id = msg_class![env; EAGLContext currentContext];
    let cache = env.objc.borrow::<EAGLContextHostObject>(context).es2_present_cache.clone();
    let window = env.window.as_mut().unwrap();
    let mut gles = super::sync_context(
        &mut env.framework_state.opengles,
        &mut env.objc,
        window,
        env.current_thread,
    )
    .unwrap();
    unsafe {
        let g = gles.as_mut();
        let old_fb = get_int(g, gles11::FRAMEBUFFER_BINDING_OES) as GLuint;
        let old_rb = get_int(g, gles11::RENDERBUFFER_BINDING_OES) as GLuint;
        let old_pack = get_int(g, gles11::PACK_ALIGNMENT);
        let old_unpack = get_int(g, gles11::UNPACK_ALIGNMENT);
        let split = oldnewios_readback::has_split_bindings(g);
        let old_read = if split {
            get_int(g, 0x8caa) as GLuint
        } else {
            old_fb
        };
        let scissor = g.IsEnabled(gles11::SCISSOR_TEST) != 0;
        let mut old_mask = [0u8; 4];
        g.GetBooleanv(gles11::COLOR_WRITEMASK, old_mask.as_mut_ptr());
        let mut old_clear = [0.0f32; 4];
        g.GetFloatv(gles11::COLOR_CLEAR_VALUE, old_clear.as_mut_ptr());
        g.Disable(gles11::SCISSOR_TEST);
        g.ColorMask(1, 1, 1, 1);
        let mut framebuffers = [0; 3];
        let mut buffers = [0; 4];
        g.GenFramebuffersOES(3, framebuffers.as_mut_ptr());
        g.GenRenderbuffersOES(4, buffers.as_mut_ptr());
        for (index, width, height, color) in [
            (0usize, 3, 2, [0.2, 0.6, 0.9, 1.0]),
            (1, 5, 3, [0.0, 1.0, 0.0, 1.0]),
            (2, 3, 2, [1.0, 0.0, 0.0, 1.0]),
        ] {
            g.BindFramebufferOES(gles11::FRAMEBUFFER_OES, framebuffers[index]);
            g.BindRenderbufferOES(gles11::RENDERBUFFER_OES, buffers[index]);
            g.RenderbufferStorageOES(gles11::RENDERBUFFER_OES, 0x8058, width, height);
            g.FramebufferRenderbufferOES(
                gles11::FRAMEBUFFER_OES,
                gles11::COLOR_ATTACHMENT0_OES,
                gles11::RENDERBUFFER_OES,
                buffers[index],
            );
            assert_eq!(g.CheckFramebufferStatusOES(gles11::FRAMEBUFFER_OES), 0x8cd5);
            g.ClearColor(color[0], color[1], color[2], color[3]);
            g.Clear(gles11::COLOR_BUFFER_BIT);
        }
        // Keep a different, larger, green FBO bound while presenting blue RB0.
        g.BindRenderbufferOES(gles11::RENDERBUFFER_OES, buffers[0]);
        g.PixelStorei(gles11::PACK_ALIGNMENT, 8);
        for active in [framebuffers[1], framebuffers[0]] {
            g.BindFramebufferOES(gles11::FRAMEBUFFER_OES, active);
            let (pixels, width, height) = read_renderbuffer(g, Vec::new()).unwrap();
            assert_eq!((width, height, pixels.len()), (3, 2, 24));
            for pixel in pixels.chunks_exact(4) {
                assert!(
                    (45..=57).contains(&pixel[0])
                        && (147..=159).contains(&pixel[1])
                        && pixel[2] >= 220
                        && pixel[3] == 255,
                    "readback pixel {:?}",
                    pixel
                );
            }
            assert_eq!(
                get_int(g, gles11::FRAMEBUFFER_BINDING_OES) as GLuint,
                active
            );
            assert_eq!(
                get_int(g, gles11::RENDERBUFFER_BINDING_OES) as GLuint,
                buffers[0]
            );
            assert_eq!(get_int(g, gles11::PACK_ALIGNMENT), 8);
        }
        assert!(
            split,
            "iOS27 native probe must exercise separate APPLE read/draw framebuffer bindings"
        );
        for (read, draw) in [
            (framebuffers[1], framebuffers[0]),
            (framebuffers[0], framebuffers[1]),
        ] {
            g.BindFramebufferOES(0x8ca8, read);
            g.BindFramebufferOES(0x8ca9, draw);
            let (pixels, width, height) = read_renderbuffer(g, Vec::new()).unwrap();
            assert_eq!((width, height, pixels.len()), (3, 2, 24));
            for pixel in pixels.chunks_exact(4) {
                assert!(
                    (45..=57).contains(&pixel[0])
                        && (147..=159).contains(&pixel[1])
                        && pixel[2] >= 220
                        && pixel[3] == 255,
                    "split readback pixel {:?}",
                    pixel
                );
            }
            assert_eq!(get_int(g, 0x8caa) as GLuint, read);
            assert_eq!(get_int(g, 0x8ca6) as GLuint, draw);
            assert_eq!(get_int(g, gles11::PACK_ALIGNMENT), 8);
        }
        // Exercise the actual shader presenter, not the readback helper.
        // A distinct destination starts red, while the selected source is
        // blue and an unrelated app FBO is green. Odd-width RGBA rows and
        // pack/unpack 8 expose accidental dependence on guest pixel layout.
        assert!(g.is_es2(), "native shader-present test requires ES2");
        g.PixelStorei(gles11::UNPACK_ALIGNMENT, 8);
        for (read, draw) in [
            (framebuffers[1], framebuffers[0]),
            (framebuffers[0], framebuffers[1]),
        ] {
            g.BindFramebufferOES(0x8ca8, read);
            g.BindFramebufferOES(0x8ca9, draw);
            present_renderbuffer_es2(
                g,
                &mut cache.borrow_mut(),
                framebuffers[2],
                (0, 0, 3, 2),
                crate::matrix::Matrix::<2>::identity(),
                None,
            );
            assert_eq!(get_int(g, 0x8caa) as GLuint, read, "present preserves READ binding");
            assert_eq!(get_int(g, 0x8ca6) as GLuint, draw, "present preserves DRAW binding");
            assert_eq!(get_int(g, gles11::PACK_ALIGNMENT), 8);
            assert_eq!(get_int(g, gles11::UNPACK_ALIGNMENT), 8);
            assert_eq!(get_int(g, gles11::RENDERBUFFER_BINDING_OES) as GLuint, buffers[0]);
            g.BindFramebufferOES(0x8ca8, framebuffers[2]);
            g.PixelStorei(gles11::PACK_ALIGNMENT, 1);
            let mut actual = [0u8; 24];
            g.ReadPixels(0, 0, 3, 2, gles11::RGBA, gles11::UNSIGNED_BYTE, actual.as_mut_ptr().cast());
            for pixel in actual.chunks_exact(4) {
                assert!((45..=57).contains(&pixel[0])
                        && (147..=159).contains(&pixel[1])
                        && pixel[2] >= 220 && pixel[3] == 255,
                        "shader presenter selected source pixel {:?}", pixel);
            }
            assert_eq!(g.GetError(), 0, "native presented pixel verification");
            g.PixelStorei(gles11::PACK_ALIGNMENT, 8);
        }
        eprintln!("[CI-ES2-PRESENT-STATE-TEST] native iOS27 actual shader-present pixels, distinct read/draw bindings and odd-width pack/unpack8 preservation passed");
        assert_eq!(cache.borrow().copy_storage, Some((3,2,0x1908)));
        g.BindRenderbufferOES(gles11::RENDERBUFFER_OES,buffers[0]);
        g.RenderbufferStorageOES(gles11::RENDERBUFFER_OES,0x8d62,5,3);
        g.BindFramebufferOES(gles11::FRAMEBUFFER_OES,framebuffers[0]);
        g.ClearColor(0.2,0.6,0.9,1.0);g.Clear(gles11::COLOR_BUFFER_BIT);
        g.BindRenderbufferOES(gles11::RENDERBUFFER_OES,buffers[2]);
        g.RenderbufferStorageOES(gles11::RENDERBUFFER_OES,0x8058,5,3);
        g.BindRenderbufferOES(gles11::RENDERBUFFER_OES,buffers[0]);
        g.BindFramebufferOES(0x8ca8,framebuffers[1]);
        g.BindFramebufferOES(0x8ca9,framebuffers[0]);
        present_renderbuffer_es2(g,&mut cache.borrow_mut(),framebuffers[2],(0,0,5,3),
            crate::matrix::Matrix::<2>::identity(),None);
        assert_eq!(cache.borrow().copy_storage,Some((5,3,0x1907)));
        assert_eq!(get_int(g,0x8caa) as GLuint,framebuffers[1]);
        assert_eq!(get_int(g,0x8ca6) as GLuint,framebuffers[0]);
        g.BindFramebufferOES(0x8ca8,framebuffers[2]);g.PixelStorei(gles11::PACK_ALIGNMENT,1);
        let mut actual=[0u8;60];
        g.ReadPixels(0,0,5,3,gles11::RGBA,gles11::UNSIGNED_BYTE,actual.as_mut_ptr().cast());
        for pixel in actual.chunks_exact(4) {
            assert!((45..=57).contains(&pixel[0]) && (147..=159).contains(&pixel[1])
                && pixel[2]>=220 && pixel[3]==255,"RGB565 GPU-copy output {pixel:?}");
        }
        assert_eq!(g.GetError(),0,"RGBA/RGB565 native GPU presentation copies");
        g.PixelStorei(gles11::PACK_ALIGNMENT,8);
        eprintln!("[CI-ES2-GPU-COPY-TEST] native iOS27 GPU-copied RGBA and RGB565 actual shader output, format change, odd-width resize and read/draw binding preservation passed");
        g.BindFramebufferOES(gles11::FRAMEBUFFER_OES, framebuffers[0]);
        // A depth-only renderbuffer cannot be read as a color attachment.
        g.BindRenderbufferOES(gles11::RENDERBUFFER_OES, buffers[3]);
        g.RenderbufferStorageOES(gles11::RENDERBUFFER_OES, 0x81a5, 3, 2);
        assert!(read_renderbuffer(g, vec![0xff; 24]).is_none());
        assert_eq!(
            get_int(g, gles11::FRAMEBUFFER_BINDING_OES) as GLuint,
            framebuffers[0]
        );
        assert_eq!(get_int(g, gles11::PACK_ALIGNMENT), 8);
        g.BindFramebufferOES(gles11::FRAMEBUFFER_OES, old_fb);
        if split {
            g.BindFramebufferOES(0x8ca8, old_read);
        }
        g.BindRenderbufferOES(gles11::RENDERBUFFER_OES, old_rb);
        g.PixelStorei(gles11::PACK_ALIGNMENT, old_pack);
        g.PixelStorei(gles11::UNPACK_ALIGNMENT, old_unpack);
        g.ColorMask(old_mask[0], old_mask[1], old_mask[2], old_mask[3]);
        g.ClearColor(old_clear[0], old_clear[1], old_clear[2], old_clear[3]);
        if scissor {
            g.Enable(gles11::SCISSOR_TEST);
        }
        g.DeleteFramebuffersOES(3, framebuffers.as_ptr());
        g.DeleteRenderbuffersOES(4, buffers.as_ptr());
    }
    eprintln!("[CI-READBACK-TEST] native iOS27 selected renderbuffer, odd-width packing, state restoration and incomplete-target rejection passed");
    eprintln!("[CI-READBACK-SPLIT-TEST] native iOS27 distinct read/draw framebuffers preserve both bindings and read the requested renderbuffer passed");
}

/// Exercise the complete native presenter, including SDL's UIKit swap.
/// Inner shader-state tests alone cannot see SDL rebinding its renderbuffer.
pub(crate) fn ci_verify_present_swap(env: &mut Environment) {
    let previous: id = msg_class![env; EAGLContext currentContext];
    for api in [1u32, 2] {
        let context: id = msg_class![env; EAGLContext alloc];
        let context: id = msg![env; context initWithAPI:api];
        assert_ne!(context, nil);
        let active: bool = msg_class![env; EAGLContext setCurrentContext:context];
        assert!(active);
        let (saved, framebuffers, buffers, split) = {
            let mut gles = super::sync_context(&mut env.framework_state.opengles,
                &mut env.objc, env.window.as_mut().unwrap(), env.current_thread).unwrap();
            unsafe {
                let g = gles.as_mut();
                let saved = oldnewios_readback::PresentBindings::capture(g);
                let split = oldnewios_readback::has_split_bindings(g);
                let mut framebuffers = [0; 2];
                let mut buffers = [0; 2];
                g.GenFramebuffersOES(2, framebuffers.as_mut_ptr());
                g.GenRenderbuffersOES(2, buffers.as_mut_ptr());
                g.Disable(gles11::SCISSOR_TEST);
                g.ColorMask(1, 1, 1, 1);
                for index in 0..2 {
                    g.BindFramebufferOES(gles11::FRAMEBUFFER_OES, framebuffers[index]);
                    g.BindRenderbufferOES(gles11::RENDERBUFFER_OES, buffers[index]);
                    g.RenderbufferStorageOES(gles11::RENDERBUFFER_OES, 0x8058, 4, 4);
                    g.FramebufferRenderbufferOES(gles11::FRAMEBUFFER_OES,
                        gles11::COLOR_ATTACHMENT0_OES, gles11::RENDERBUFFER_OES, buffers[index]);
                    assert_eq!(g.CheckFramebufferStatusOES(gles11::FRAMEBUFFER_OES), 0x8cd5);
                    if index == 0 { g.ClearColor(0.2, 0.6, 0.9, 1.0); }
                    else { g.ClearColor(0.0, 1.0, 0.0, 1.0); }
                    g.Clear(gles11::COLOR_BUFFER_BIT);
                }
                g.BindRenderbufferOES(gles11::RENDERBUFFER_OES, buffers[0]);
                g.BindFramebufferOES(gles11::FRAMEBUFFER_OES, framebuffers[0]);
                if split { g.BindFramebufferOES(0x8ca8, framebuffers[1]); }
                (saved, framebuffers, buffers, split)
            }
        };
        for frame in 0..3 {
            unsafe { present_renderbuffer(env, context); }
            let mut gles = super::sync_context(&mut env.framework_state.opengles,
                &mut env.objc, env.window.as_mut().unwrap(), env.current_thread).unwrap();
            unsafe {
                let g = gles.as_mut();
                assert_eq!(get_int(g, gles11::RENDERBUFFER_BINDING_OES) as GLuint,
                    buffers[0], "ES{api} frame{frame}: selected renderbuffer after actual UIKit swap");
                assert_eq!(get_int(g, gles11::FRAMEBUFFER_BINDING_OES) as GLuint, framebuffers[0]);
                if split { assert_eq!(get_int(g, 0x8caa) as GLuint, framebuffers[1]); }
                let (pixels, width, height) = read_renderbuffer(g, Vec::new()).unwrap();
                assert_eq!((width, height), (4, 4));
                for pixel in pixels.chunks_exact(4) {
                    assert!((45..=57).contains(&pixel[0]) && (147..=159).contains(&pixel[1])
                        && pixel[2] >= 220 && pixel[3] == 255, "ES{api} retained source {pixel:?}");
                }
            }
        }
        if api == 1 {
            // Verify the private copied texture's actual pixels after reuse
            // and a size change. No stale/undefined storage may be sampled.
            for (width, height, color) in [(4,4,[0.2,0.6,0.9,1.0]), (5,3,[1.0,0.0,0.0,1.0])] {
                {
                    let mut gl = super::sync_context(&mut env.framework_state.opengles,
                        &mut env.objc,env.window.as_mut().unwrap(),env.current_thread).unwrap();
                    unsafe {
                        let g=gl.as_mut();
                        g.BindRenderbufferOES(gles11::RENDERBUFFER_OES,buffers[0]);
                        g.RenderbufferStorageOES(gles11::RENDERBUFFER_OES,0x8058,width,height);
                        g.BindFramebufferOES(gles11::FRAMEBUFFER_OES,framebuffers[0]);
                        g.ClearColor(color[0],color[1],color[2],color[3]);
                        g.Clear(gles11::COLOR_BUFFER_BIT);
                    }
                }
                unsafe { present_renderbuffer(env,context); }
                let texture=env.objc.borrow::<EAGLContextHostObject>(context)
                    .es1_present_texture.borrow().name();
                assert_ne!(texture,0);
                let mut gl = super::sync_context(&mut env.framework_state.opengles,
                    &mut env.objc,env.window.as_mut().unwrap(),env.current_thread).unwrap();
                unsafe {
                    let g=gl.as_mut();
                    let bindings=oldnewios_readback::PresentBindings::capture(g);
                    let target=if split {0x8ca8} else {gles11::FRAMEBUFFER_OES};
                    let mut check=0;
                    g.GenFramebuffersOES(1,&mut check);g.BindFramebufferOES(target,check);
                    g.FramebufferTexture2DOES(target,gles11::COLOR_ATTACHMENT0_OES,gles11::TEXTURE_2D,texture,0);
                    assert_eq!(g.CheckFramebufferStatusOES(target),0x8cd5);
                    let mut pixel=[0u8;4];
                    g.ReadPixels(1,1,1,1,gles11::RGBA,gles11::UNSIGNED_BYTE,pixel.as_mut_ptr().cast());
                    for channel in 0..3 {
                        let expected=(color[channel]*255.0f32).round() as i32;
                        assert!((i32::from(pixel[channel])-expected).abs()<=6,
                            "ES1 copied texture {width}x{height} color={color:?} pixel={pixel:?}");
                    }
                    assert_eq!(g.GetError(),0);
                    g.DeleteFramebuffersOES(1,&check);bindings.restore(g);
                }
            }
            eprintln!("[CI-ES1-PRESENT-TEXTURE-TEST] native iOS27 actual copied texture pixels after reuse, frame color change and drawable resize passed");
            // The preceding resize left the selected resolve drawable 5x3.
            let mut gl = super::sync_context(&mut env.framework_state.opengles,
                &mut env.objc,env.window.as_mut().unwrap(),env.current_thread).unwrap();
            unsafe {
                let g=gl.as_mut();
                let bindings=oldnewios_readback::PresentBindings::capture(g);
                let (mut sample_fb,mut sample_rb)=(0,0);
                g.GenFramebuffersOES(1,&mut sample_fb);g.GenRenderbuffersOES(1,&mut sample_rb);
                g.BindFramebufferOES(gles11::FRAMEBUFFER_OES,sample_fb);
                g.BindRenderbufferOES(gles11::RENDERBUFFER_OES,sample_rb);
                g.RenderbufferStorageMultisampleAPPLE(gles11::RENDERBUFFER_OES,4,0x8058,5,3);
                let mut samples=0;
                g.GetRenderbufferParameterivOES(gles11::RENDERBUFFER_OES,0x8cab,&mut samples);
                assert_eq!(samples,4,"ES1 must allocate real multisample storage");
                g.FramebufferRenderbufferOES(gles11::FRAMEBUFFER_OES,gles11::COLOR_ATTACHMENT0_OES,
                    gles11::RENDERBUFFER_OES,sample_rb);
                assert_eq!(g.CheckFramebufferStatusOES(gles11::FRAMEBUFFER_OES),0x8cd5);
                g.Disable(gles11::SCISSOR_TEST);g.ColorMask(1,1,1,1);
                g.ClearColor(0.2,0.6,0.9,1.0);g.Clear(gles11::COLOR_BUFFER_BIT);
                g.BindFramebufferOES(0x8ca8,sample_fb);
                g.BindFramebufferOES(0x8ca9,framebuffers[0]);
                g.ResolveMultisampleFramebufferAPPLE();
                assert_eq!(g.GetError(),0,"native ES1 APPLE allocation/resolve");
                g.BindRenderbufferOES(gles11::RENDERBUFFER_OES,buffers[0]);
                let (pixels,width,height)=read_renderbuffer(g,Vec::new()).unwrap();
                assert_eq!((width,height),(5,3));
                for pixel in pixels.chunks_exact(4) {
                    assert!((45..=57).contains(&pixel[0]) && (147..=159).contains(&pixel[1])
                        && pixel[2]>=220 && pixel[3]==255,"ES1 resolved pixels {pixel:?}");
                }
                g.DeleteFramebuffersOES(1,&sample_fb);g.DeleteRenderbuffersOES(1,&sample_rb);
                bindings.restore(g);
            }
            eprintln!("[CI-ES1-MSAA-TEST] native iOS27 real four-sample ES1 storage and APPLE resolve into the selected drawable produce expected pixels passed");
        }
        {
            let mut gles = super::sync_context(&mut env.framework_state.opengles,
                &mut env.objc, env.window.as_mut().unwrap(), env.current_thread).unwrap();
            unsafe {
                let g = gles.as_mut();
                saved.restore(g);
                g.DeleteFramebuffersOES(2, framebuffers.as_ptr());
                g.DeleteRenderbuffersOES(2, buffers.as_ptr());
            }
        }
        let _: bool = msg_class![env; EAGLContext setCurrentContext:previous];
        release(env, context);
    }
    eprintln!("[CI-PRESENT-SWAP-TEST] native iOS27 ES1 and ES2 three actual UIKit swaps preserve selected renderbuffer, draw/read framebuffers and guest pixels passed");
    ci_verify_es2_context_cache(env);
}

fn ci_verify_es2_context_cache(env: &mut Environment) {
    let previous: id = msg_class![env; EAGLContext currentContext];
    let a: id = msg_class![env; EAGLContext alloc];
    let a: id = msg![env; a initWithAPI:2u32];
    let b: id = msg_class![env; EAGLContext alloc];
    let b: id = msg![env; b initWithAPI:2u32];
    let group: id = msg![env; a sharegroup];
    let c: id = msg_class![env; EAGLContext alloc];
    let c: id = msg![env; c initWithAPI:2u32 sharegroup:group];
    for context in [a, b, a, c, b, c] {
        assert_ne!(context, nil);
        let active: bool = msg_class![env; EAGLContext setCurrentContext:context];
        assert!(active);
        // Reads the shader destination pixels, not only the guest source.
        ci_verify_readback(env);
    }
    let _: bool = msg_class![env; EAGLContext setCurrentContext:c];
    release(env, a);
    ci_verify_readback(env);
    let _: bool = msg_class![env; EAGLContext setCurrentContext:b];
    release(env, c);
    ci_verify_readback(env);
    let _: bool = msg_class![env; EAGLContext setCurrentContext:previous];
    release(env, b);
    eprintln!("[CI-ES2-CONTEXT-CACHE-TEST] native iOS27 independent and shared contexts preserve actual shader output across switching and sibling destruction passed");
}
