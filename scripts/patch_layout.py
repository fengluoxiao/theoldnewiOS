"""Give every UIView deferred layout, including dynamically-created controls."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/uikit/ui_view.rs'
    replace_once(path, '- (())setNeedsDisplay {', '''- (())recursivelyForceDisplayIfNeeded {
    oldnewios_layout::display_subtree(env, this);
}

- (())setNeedsDisplay {''')
    replace_once(path, '    pub(super) views: Vec<id>,',
                 '    pub(super) views: Vec<id>,\n    layout_pending: bool,')
    replace_once(path, '    subviews: Vec<id>,',
                 '    subviews: Vec<id>,\n    needs_layout: bool,\n    layout_active: bool,')
    replace_once(path, '            subviews: Vec::new(),',
                 '            subviews: Vec::new(),\n            needs_layout: false,\n            layout_active: false,')
    replace_once(path, '    env.framework_state.uikit.ui_view.views.push(this);',
                 '    env.framework_state.uikit.ui_view.views.push(this);\n    oldnewios_layout::invalidate(env, this);')
    replace_once(path, '- (())setNeedsLayout { }\n- (())layoutIfNeeded { }\n', '')
    replace_once(path, '''- (())layoutIfNeeded {
    () = msg![env; this layoutSubviews];
}''', '''- (())layoutIfNeeded {
    oldnewios_layout::layout_subtree(env, this);
}''')
    replace_once(path, '''- (())setNeedsLayout {
    // In a real implementation this would mark the view as needing layout
    // on the next run loop iteration. Since we don't track dirty flags,
    // this is a no-op — layoutSubviews will be called when appropriate.
}''', '''- (())setNeedsLayout {
    oldnewios_layout::invalidate(env, this);
}''')
    for property in ['Bounds', 'Frame']:
        value=property.lower()
        before=f'''    let layer = env.objc.borrow::<UIViewHostObject>(this).layer;
    msg![env; layer set{property}:{value}]
}}'''
        after=f'''    let layer = env.objc.borrow::<UIViewHostObject>(this).layer;
    let old_bounds: CGRect = msg![env; layer bounds];
    () = msg![env; layer set{property}:{value}];
    let new_bounds: CGRect = msg![env; layer bounds];
    if old_bounds != new_bounds {{
        oldnewios_layout::resize_subviews(env,this,old_bounds,new_bounds);
        oldnewios_layout::geometry_changed(env, this);
    }}
}}'''
        replace_once(path, before, after)
    # Autoresizing is driven by the bounds delta, before subclass layout.
    # Recomputing margins against the new size makes flexible widths/heights
    # algebraic no-ops and leaves initially zero-sized child controllers blank.
    source=path.read_text(encoding='utf-8')
    a=source.index('- (())layoutSubviews {')
    b=source.index('- (())setNeedsLayout {',a)
    # Preserve any methods between the default layout body and setNeedsLayout.
    brace=source.index('{',a);level=1;end=brace+1
    while level:
        if source[end]=='{':level+=1
        elif source[end]=='}':level-=1
        end+=1
    assert end<=b
    source=source[:a]+'- (())layoutSubviews { }'+source[end:]
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(path, '        let this_layer = this_obj.layer;\n        () = msg![env; this_layer addSublayer:subview_layer];',
                 '        let this_layer = this_obj.layer;\n        () = msg![env; this_layer addSublayer:subview_layer];\n        oldnewios_layout::invalidate(env, this);')
    for selector in ['atIndex:(NSInteger)index', 'belowSubview:(id)sibling', 'aboveSubview:(id)sibling']:
        before=f'- (())insertSubview:(id)view {selector} {{'
        replace_once(path, before, before+'\n    oldnewios_layout::invalidate(env, this);')
    replace_once(path, '    msg![env; layer setHidden:hidden]\n}',
                 '    () = msg![env; layer setHidden:hidden];\n    if !hidden { oldnewios_layout::invalidate(env, this); }\n}')
    with path.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\npub(crate) mod oldnewios_layout;\n')
    composition=destination/'src/frameworks/core_animation/composition.rs'
    replace_once(composition,
        'pub fn recomposite_if_necessary(env: &mut Environment, force: bool) -> Option<Instant> {',
        'pub fn recomposite_if_necessary(env: &mut Environment, force: bool) -> Option<Instant> {\n'
        '    crate::frameworks::uikit::ui_view::oldnewios_layout::flush(env);')
    eagl=destination/'src/frameworks/opengles/eagl.rs'
    replace_once(eagl, '    let fullscreen_layer = find_fullscreen_eagl_layer(env);',
                 '    crate::frameworks::uikit::ui_view::oldnewios_layout::flush(env);\n'
                 '    let fullscreen_layer = find_fullscreen_eagl_layer(env);')
