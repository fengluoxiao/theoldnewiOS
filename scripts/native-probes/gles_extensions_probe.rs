// Native ES2 pixel checks for extension dispatch, divisors and ARM32 indices.
pub(crate) fn ci_verify_native_extensions(env: &mut Environment) {
    use crate::abi::CallFromHost;
    use crate::objc::{msg, msg_class};
    macro_rules! ext {
        ($name:literal, $args:expr) => {{
            let f = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, $name).unwrap();
            let _: () = f.call_from_host(env, $args);
        }};
    }
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let previous: crate::objc::id = msg_class![env; EAGLContext currentContext];
    let context: crate::objc::id = msg_class![env; EAGLContext alloc];
    let context: crate::objc::id = msg![env; context initWithAPI:2u32];
    let ok: bool = msg_class![env; EAGLContext setCurrentContext:context];
    assert!(ok);
    let (program, shaders, textures, framebuffer, buffers) = with_ctx_and_mem(env, |g, _| unsafe {
        while g.GetError() != 0 {}
        let vs = g.CreateShader(0x8b31);
        let fs = g.CreateShader(0x8b30);
        for (shader, source) in [
            (vs, b"attribute vec2 offset; attribute vec2 anchor; void main(){gl_Position=vec4(offset+anchor,0.,1.);gl_PointSize=4.;}\0".as_slice()),
            (fs, b"precision mediump float; void main(){gl_FragColor=vec4(1.,0.,0.,1.);}\0".as_slice()),
        ] {
            let source = source.as_ptr().cast();
            g.ShaderSource(shader, 1, &source, std::ptr::null());
            g.CompileShader(shader);
            let mut ok = 0; g.GetShaderiv(shader, 0x8b81, &mut ok); assert_eq!(ok, 1);
        }
        let program = g.CreateProgram();
        g.AttachShader(program, vs); g.AttachShader(program, fs);
        g.BindAttribLocation(program, 0, b"offset\0".as_ptr().cast());
        g.BindAttribLocation(program, 1, b"anchor\0".as_ptr().cast());
        g.LinkProgram(program);
        let mut ok = 0; g.GetProgramiv(program, 0x8b82, &mut ok); assert_eq!(ok, 1);
        g.UseProgram(program);
        let mut textures = [0; 2];g.GenTextures(2, textures.as_mut_ptr());
        let mut framebuffer = 0;g.GenFramebuffersOES(1, &mut framebuffer);
        let mut buffers = [0; 2];g.GenBuffers(2, buffers.as_mut_ptr());
        g.BindBuffer(0x8892, buffers[0]);
        let vertices = [-0.5f32, 0., 0.5, 0., 0., 0.];
        g.BufferData(0x8892, 24, vertices.as_ptr().cast(), 0x88e4);
        g.VertexAttribPointer(0, 2, 0x1406, 0, 0, std::ptr::null());
        g.VertexAttribPointer(1, 2, 0x1406, 0, 0, 16usize as *const _);
        g.EnableVertexAttribArray(0);g.EnableVertexAttribArray(1);
        g.BindBuffer(0x8893, buffers[1]);
        let indices = [99u8, 0];
        g.BufferData(0x8893, 2, indices.as_ptr().cast(), 0x88e4);
        g.BindBuffer(0x8893, 0);
        assert_eq!(g.GetError(), 0);
        (program, [vs, fs], textures, framebuffer, buffers)
    });
    ext!("_glVertexAttribDivisorEXT", (0u32, 1u32));
    for texture in textures {
        glBindTexture(env, 0x0de1, texture);
        ext!("_glTexStorage2DEXT", (0x0de1u32, 1i32, 0x8058u32, 16i32, 8i32));
    }
    with_ctx_and_mem(env, |g, _| unsafe {
        g.BindFramebufferOES(0x8d40, framebuffer);
        g.FramebufferTexture2DOES(0x8d40, 0x8ce0, 0x0de1, textures[0], 0);
        assert_eq!(g.CheckFramebufferStatusOES(0x8d40), 0x8cd5);
        g.Viewport(0, 0, 16, 8);g.Disable(0x0c11);g.Disable(0x0be2);
        assert_eq!(g.GetError(), 0);
    });
    let client_indices = env.mem.alloc_and_write(0u8);
    for draw in 0..3 {
        with_ctx_and_mem(env, |g, _| unsafe { g.ClearColor(0., 0., 1., 1.);g.Clear(0x4000); });
        if draw == 0 {
            ext!("_glDrawArraysInstancedEXT", (0u32, 0i32, 1i32, 2i32));
        } else {
            if draw == 2 { with_ctx_and_mem(env, |g, _| unsafe { g.BindBuffer(0x8893, buffers[1]); }); }
            let indices = if draw == 1 { client_indices.cast_const().cast() } else { ConstVoidPtr::from_bits(1) };
            ext!("_glDrawElementsInstancedEXT", (0u32, 1i32, 0x1401u32, indices, 2i32));
        }
        ext!("_glCopyTextureLevelsAPPLE", (textures[1], textures[0], 0i32, 1i32));
        with_ctx_and_mem(env, |g, _| unsafe {
            assert_eq!(g.GetError(), 0, "extension draw/copy error in case {draw}");
            g.FramebufferTexture2DOES(0x8d40, 0x8ce0, 0x0de1, textures[1], 0);
            let mut pixels = [0u8; 16 * 8 * 4];
            g.ReadPixels(0, 0, 16, 8, 0x1908, 0x1401, pixels.as_mut_ptr().cast());
            for (x, expected) in [(4usize, [255, 0, 0, 255]), (12, [255, 0, 0, 255]), (8, [0, 0, 255, 255])] {
                assert_eq!(&pixels[(4 * 16 + x) * 4..][..4], &expected, "draw {draw} at x={x}");
            }
            g.FramebufferTexture2DOES(0x8d40, 0x8ce0, 0x0de1, textures[0], 0);
        });
    }
    env.mem.free(client_indices.cast());
    with_ctx_and_mem(env, |g, _| unsafe {
        g.DeleteProgram(program);for shader in shaders {g.DeleteShader(shader);}
        g.DeleteBuffers(2, buffers.as_ptr());g.DeleteTextures(2, textures.as_ptr());
        g.DeleteFramebuffersOES(1, &framebuffer);
    });
    let _: bool = msg_class![env; EAGLContext setCurrentContext:previous];
    crate::objc::release(env, context);
    *env.cpu.regs_mut() = regs;env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-GLES-EXTENSIONS-TEST] native iOS27 ES2 instanced pixels, divisors, client and EBO offset indices, immutable storage and copied texture pixels passed");
}
