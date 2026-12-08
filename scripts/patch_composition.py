"""Keep UIKit bitmap orientation explicit and yield after slow composition."""


def apply(destination, replace_once):
    layer = destination / 'src/frameworks/core_animation/ca_layer.rs'
    replace_once(layer, '    pub(super) cg_context: Option<CGContextRef>,',
                 '    pub(super) cg_context: Option<CGContextRef>,\n    pub(crate) cg_context_is_uikit: bool,')
    replace_once(layer, 'pub(super) struct CALayerHostObject {',
                 'pub(crate) struct CALayerHostObject {')
    replace_once(layer, 'cg_context: None,',
                 'cg_context: None,\n        cg_context_is_uikit: false,')
    view = destination / 'src/frameworks/uikit/ui_view.rs'
    replace_once(view, '- (())drawLayer:(id)layer inContext:(CGContextRef)context {',
                 '- (())drawLayer:(id)layer inContext:(CGContextRef)context {\n'
                 '    env.objc.borrow_mut::<crate::frameworks::core_animation::ca_layer::CALayerHostObject>(layer).cg_context_is_uikit = true;')
    composition = destination / 'src/frameworks/core_animation/composition.rs'
    replace_once(composition, '''            if host_obj.contents != nil {
                misc.basic_square_buffer''', '''            if host_obj.contents != nil || host_obj.cg_context_is_uikit {
                // UIView's drawLayer sets a top-left CTM. Its bitmap is already
                // in top-to-bottom order; flipping the UVs again inverts text.
                misc.basic_square_buffer''')
    replace_once(composition, '''    animation_state.update_started_and_finished_animations(env);

    new_recomposite_next''', '''    animation_state.update_started_and_finished_animations(env);

    // A slow frame must not leave an already-expired deadline behind. The
    // run loop would immediately draw again and starve guest timers/input.
    let completed = Instant::now();
    let next = new_recomposite_next.map(|next| {
        if next <= completed { completed + ns_time_interval_to_duration_or_zero(interval) }
        else { next }
    });
    env.framework_state.core_animation.composition.recomposite_next = next;
    next''')
