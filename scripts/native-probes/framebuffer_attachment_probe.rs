// Appended to gles_guest for tests of the actual guest entry point.
pub(super) fn ci_verify_framebuffer_attachments(env: &mut Environment) {
    use crate::objc::{id, msg, msg_class, nil, release};
    let previous: id = msg_class![env; EAGLContext currentContext];
    let context: id = msg_class![env; EAGLContext alloc];
    let context: id = msg![env; context initWithAPI:2u32];
    assert_ne!(context, nil);
    let active: bool = msg_class![env; EAGLContext setCurrentContext:context];
    assert!(active);
    let (framebuffer, color) = with_ctx_and_mem(env, |g, _| unsafe {
        let (mut f, mut r) = (0, 0);
        g.GenFramebuffersOES(1, &mut f); g.GenRenderbuffersOES(1, &mut r);
        g.BindFramebufferOES(0x8d40, f); g.BindRenderbufferOES(0x8d41, r);
        (f, r)
    });
    for samples in [0, 4] {
        for (width, height) in [(3, 2), (5, 4)] {
            with_ctx_and_mem(env, |g, _| unsafe {
                g.BindRenderbufferOES(0x8d41, color);
                if samples == 0 { g.RenderbufferStorageOES(0x8d41, 0x8058, width, height); }
                else { g.RenderbufferStorageMultisampleAPPLE(0x8d41, samples, 0x8058, width, height); }
                assert_eq!(g.GetError(), 0, "native color storage allocation");
            });
            // This is the production ARM32 API implementation, not a direct
            // driver-only attachment that could bypass compatibility changes.
            glFramebufferRenderbufferOES(env, 0x8d40, 0x8ce0, 0x8d41, color);
            with_ctx_and_mem(env, |g, _| unsafe {
                assert_eq!(g.CheckFramebufferStatusOES(0x8d40), 0x8cd5,
                    "color-only FBO must remain complete after {samples}x storage/resize");
                let mut depth = -1;
                g.GetFramebufferAttachmentParameterivOES(0x8d40, 0x8d00, 0x8cd0, &mut depth);
                assert_eq!(depth, 0, "guest did not attach depth storage");
                assert_eq!(g.GetError(), 0);
            });
        }
    }
    glFramebufferRenderbufferOES(env, 0x8d40, 0x8ce0, 0x8d41, 0);
    with_ctx_and_mem(env, |g, _| unsafe {
        let mut name = -1;
        g.GetFramebufferAttachmentParameterivOES(0x8d40, 0x8ce0, 0x8cd1, &mut name);
        assert_eq!(name, 0, "detaching color must not invent another attachment");
        g.BindFramebufferOES(0x8d40, 0); g.BindRenderbufferOES(0x8d41, 0);
        g.DeleteFramebuffersOES(1, &framebuffer); g.DeleteRenderbuffersOES(1, &color);
        assert_eq!(g.GetError(), 0);
    });
    let _: bool = msg_class![env; EAGLContext setCurrentContext:previous];
    release(env, context);
    eprintln!("[CI-FRAMEBUFFER-ATTACHMENT-TEST] native iOS27 guest color-only attachment, resize, four-sample completeness and detach preserve the requested attachment set passed");
}
