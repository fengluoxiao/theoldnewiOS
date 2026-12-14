"""Distinguish UIView's opaque flag, backing opacity and image coverage."""
def apply(root, replace_once):
    view = root / 'src/frameworks/uikit/ui_view.rs'
    layer = root / 'src/frameworks/core_animation/ca_layer.rs'
    replace_once(view, 'pub(crate) struct UIViewHostObject {',
        'pub(crate) struct UIViewHostObject {\n    requested_opaque: bool,')
    replace_once(view, '            layer: nil,',
        '            layer: nil,\n            requested_opaque: true,')
    replace_once(layer, '/// Called from UIView when a pattern-based UIColor is set as backgroundColor.',
        '''// A nil background preserves the view's drawing contract. A clear
// color is different: even an opaque view must allow the parent through.
pub(crate) fn sync_view_opacity(env: &mut Environment, layer: id, requested: bool) {
    if layer == nil { return; }
    let h = env.objc.borrow::<CALayerHostObject>(layer);
    let opaque = requested && h.background_pattern_cg_image == nil
        && h.background_color.as_ref().map_or(true, |color| color.a >= 1.0);
    if h.opaque != opaque {
        () = msg![env; layer setOpaque:opaque];
    }
}

/// Called from UIView when a pattern-based UIColor is set as backgroundColor.''')
    replace_once(view, '''- (bool)isOpaque {
    let layer = env.objc.borrow::<UIViewHostObject>(this).layer;
    msg![env; layer isOpaque]
}
- (())setOpaque:(bool)opaque {
    let layer = env.objc.borrow::<UIViewHostObject>(this).layer;
    msg![env; layer setOpaque:opaque]
}''', '''- (bool)isOpaque { env.objc.borrow::<UIViewHostObject>(this).requested_opaque }
- (())setOpaque:(bool)opaque {
    let h = env.objc.borrow_mut::<UIViewHostObject>(this);
    h.requested_opaque = opaque;
    let layer = h.layer;
    crate::frameworks::core_animation::ca_layer::sync_view_opacity(env, layer, opaque);
}''')
    replace_once(view, '''            () = msg![env; layer setBackgroundColor:clear];
            return;''', '''            () = msg![env; layer setBackgroundColor:clear];
            let opaque = env.objc.borrow::<UIViewHostObject>(this).requested_opaque;
            crate::frameworks::core_animation::ca_layer::sync_view_opacity(env, layer, opaque);
            return;''')
    replace_once(view, '    () = msg![env; layer setBackgroundColor:cg_color];',
        '''    use crate::frameworks::core_animation::ca_layer;
    if layer != nil { ca_layer::set_background_pattern_cg_image(env, layer, nil); }
    () = msg![env; layer setBackgroundColor:cg_color];
    let opaque = env.objc.borrow::<UIViewHostObject>(this).requested_opaque;
    ca_layer::sync_view_opacity(env, layer, opaque);''')
    replace_once(root/'src/frameworks/core_animation/composition.rs',
        'if opacity == 1.0 && host_obj.opaque && !have_background {',
        '''// A CGImage's coverage alpha remains meaningful even when its view
        // advertises opaque drawing. Opaque GL and drawRect backings retain
        // their existing behavior, independently checked against UIKit.
        if opacity == 1.0 && host_obj.opaque && !have_background
            && host_obj.contents == nil {''')
