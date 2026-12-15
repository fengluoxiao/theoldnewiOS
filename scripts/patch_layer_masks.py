"""Own UIView masks separately and composite CALayer alpha on the native GPU."""


def apply(root, replace_once):
    view = root / 'src/frameworks/uikit/ui_view.rs'
    replace_once(view, '    superview: id,', '    superview: id,\n    mask_view: id,\n    mask_owner: id,')
    replace_once(view, '            superview: nil,', '            superview: nil,\n            mask_view: nil,\n            mask_owner: nil,')
    replace_once(view, '- (())dealloc {', '- (())dealloc {\n    oldnewios_mask::dispose(env,this);')
    replace_once(view, '- (id)layer {', '''- (id)maskView {env.objc.borrow::<UIViewHostObject>(this).mask_view}
- (())setMaskView:(id)mask {oldnewios_mask::set(env,this,mask);}
- (id)layer {''')
    with view.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\nmod oldnewios_mask;\n')
    layout = root / 'src/frameworks/uikit/ui_view/oldnewios_layout.rs'
    # The mask is not in -subviews, but needs its own layout/drawing traversal.
    source=layout.read_text(encoding='utf-8')
    before='    let children = env.objc.borrow::<UIViewHostObject>(view).subviews.clone();\n    for &child in &children {'
    assert source.count(before)==2, 'Expected layout and recursive-display traversals'
    source=source.replace(before, '''    let h=env.objc.borrow::<UIViewHostObject>(view);
    let mut children=h.subviews.clone();
    if h.mask_view!=nil {children.push(h.mask_view);}
    for &child in &children {''')
    layout.write_text(source,encoding='utf-8',newline='\n')
    composition = root / 'src/frameworks/core_animation/composition.rs'
    replace_once(composition, '    misc_gl_objects: Option<MiscGlObjects>,',
                 '    misc_gl_objects: Option<MiscGlObjects>,\n    masks: oldnewios_masks::State,')
    replace_once(composition, 'unsafe fn composite_layer_recursive(', '''unsafe fn composite_layer_recursive(
    env: &mut Environment, animation_state: &mut animation::State, layer: id,
    transform: Matrix<4>, opacity: CGFloat,
) {
    let mask=env.objc.borrow::<CALayerHostObject>(layer).mask;
    if mask!=nil {
        oldnewios_masks::composite(env,animation_state,layer,mask,transform,opacity);
    } else {
        composite_layer_unmasked(env,animation_state,layer,transform,opacity);
    }
}
unsafe fn composite_layer_unmasked(''')
    with composition.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\nmod oldnewios_masks;\n')
    replace_once(composition, 'fn traverse(objc: &ObjC, layer: id, layers_needing_display: &mut Vec<id>) {',
                 'fn traverse(objc: &ObjC, layer: id, layers_needing_display: &mut Vec<id>, seen: &mut std::collections::HashSet<id>) {\n        if !seen.insert(layer) {return;}')
    replace_once(composition, '            traverse(objc, layer, layers_needing_display);',
                 '            traverse(objc, layer, layers_needing_display, seen);')
    replace_once(composition, '        for &layer in &host_obj.sublayers {',
                 '        if host_obj.mask!=nil {traverse(objc,host_obj.mask,layers_needing_display,seen);}\n        for &layer in &host_obj.sublayers {')
    replace_once(composition, '    traverse(&env.objc, root_layer, &mut layers_needing_display);',
                 '    traverse(&env.objc, root_layer, &mut layers_needing_display, &mut std::collections::HashSet::new());')
    replace_once(composition, '''    for layer in layers_needing_display {
        () = msg![env; layer displayIfNeeded];
    }''', '''    for &layer in &layers_needing_display {crate::objc::retain(env,layer);}
    for layer in layers_needing_display {
        () = msg![env; layer displayIfNeeded];
        crate::objc::release(env,layer);
    }''')
