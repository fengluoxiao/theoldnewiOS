// CI-only checks for CALayer dispatch and GL backing-store ownership.
static CI_LAYER_DISPLAYS: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
pub(crate) fn ci_display_callback() {
    CI_LAYER_DISPLAYS.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
}
pub(crate) fn ci_verify_layer_display(env: &mut Environment, gl_layer: id) {
    use std::sync::atomic::Ordering::SeqCst;
    let probe: id = msg_class![env; OldNewiOSDisplayProbeLayer new];
    CI_LAYER_DISPLAYS.store(0, SeqCst);
    () = msg![env; probe setNeedsDisplay];
    () = msg![env; probe displayIfNeeded];
    () = msg![env; probe displayIfNeeded];
    assert_eq!(CI_LAYER_DISPLAYS.load(SeqCst), 1, "display override must run exactly once per invalidation");
    () = msg![env; probe display];
    assert_eq!(CI_LAYER_DISPLAYS.load(SeqCst), 2, "explicit display must dispatch to the subclass");
    release(env, probe);
    () = msg![env; gl_layer setNeedsDisplay];
    () = msg![env; gl_layer displayIfNeeded];
    let host = env.objc.borrow::<CALayerHostObject>(gl_layer);
    assert!(host.cg_context.is_none(), "EAGL display must not create a bitmap over GL content");
    let (pixels, width, height) = host.presented_pixels.as_ref().expect("GLKit must present into the composited layer");
    assert!(*width > 0 && *height > 0);
    let i = (((height / 2) * width + width / 2) * 4) as usize;
    let p = &pixels[i..i+4];
    assert!((45..=57).contains(&p[0]) && (147..=159).contains(&p[1]) && p[2] >= 220 && p[3] == 255,
        "GL backing must preserve the rendered color: {p:?}");
    eprintln!("[CI-LAYER-DISPLAY-TEST] native iOS27 display override dispatch, dirty coalescing and GLKit composited pixels without bitmap backing passed");
}
