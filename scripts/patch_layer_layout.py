"""Bridge CALayer layout state to its owning UIView and real delegate callbacks."""


def apply(root, replace_once):
    path=root/'src/frameworks/core_animation/ca_layer.rs'
    replace_once(path,'    pub(super) needs_display: bool,',
                 '    pub(super) needs_display: bool,\n    needs_layout: bool,\n    layout_active: bool,')
    replace_once(path,'        needs_display: false,',
                 '        needs_display: false,\n        needs_layout: false,\n        layout_active: false,')
    replace_once(path,'- (bool)needsDisplay {', '''- (bool)needsLayout {oldnewios_layout::needs(env,this)}
- (())setNeedsLayout {oldnewios_layout::invalidate(env,this)}
- (())layoutIfNeeded {oldnewios_layout::layout(env,this)}
- (())layoutSublayers {
    let delegate=env.objc.borrow::<CALayerHostObject>(this).delegate;
    if delegate!=nil && env.objc.object_has_method_named(&env.mem,delegate,"layoutSublayersOfLayer:") {
        ()=msg![env;delegate layoutSublayersOfLayer:this];
    }
}
- (bool)needsDisplay {''')
    replace_once(path,'- (())displayIfNeeded {','- (())displayIfNeeded {\n    oldnewios_layout::layout(env,this);')
    with path.open('a',encoding='utf-8') as f:f.write('\nmod oldnewios_layout;\n')
