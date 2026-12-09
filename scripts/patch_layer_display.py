"""Dispatch layer invalidation through display instead of bypassing subclasses."""


def apply(root, replace_once):
    path = root / 'src/frameworks/core_animation/ca_layer.rs'
    replace_once(path, '''- (())displayIfNeeded {
    let &mut CALayerHostObject {
        ref mut needs_display,
        delegate,
        ..
    } = env.objc.borrow_mut(this);
    if !std::mem::take(needs_display) { return; }
    if delegate == nil { return; }''', '''- (())displayIfNeeded {
    if !std::mem::take(&mut env.objc.borrow_mut::<CALayerHostObject>(this).needs_display) {
        return;
    }
    // CALayer subclasses own how their contents are produced. In particular,
    // an EAGL layer must never allocate a bitmap over its presented GL pixels.
    () = msg![env; this display];
}

- (())display {
    env.objc.borrow_mut::<CALayerHostObject>(this).needs_display = false;
    let delegate = env.objc.borrow::<CALayerHostObject>(this).delegate;
    if delegate == nil { return; }''')
    path = root / 'src/frameworks/core_animation/ca_eagl_layer.rs'
    replace_once(path, '''- (())display {
    // No-op: the layer is presented via EAGLContext presentRenderBuffer:.
}''', '''- (())display {
    env.objc.borrow_mut::<CALayerHostObject>(this).needs_display = false;
    let delegate = env.objc.borrow::<CALayerHostObject>(this).delegate;
    if delegate == nil { return; }
    let class = crate::objc::ObjC::read_isa(delegate, &env.mem);
    if env.objc.class_has_method_named(class, "displayLayer:") {
        () = msg![env; delegate displayLayer:this];
    }
    // EAGL owns this backing store. Do not fall back to drawLayer:inContext:.
}''')
    path = root / 'src/frameworks/gl_kit.rs'
    replace_once(path, '- (())drawLayer:(id)_layer inContext:(CGContextRef)_context {', '''- (())displayLayer:(id)_layer {
    if env.objc.borrow::<GLKViewHostObject>(this).enable_set_needs_display
        && !env.objc.borrow::<GLKViewHostObject>(this).drawable.drawing {
        drawable::display(env,this);
    }
}
- (())drawLayer:(id)_layer inContext:(CGContextRef)_context {''')
