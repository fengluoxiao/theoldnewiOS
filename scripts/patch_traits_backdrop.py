"""Restore shared trait queries and legacy backdrop content containers."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/uikit.rs'
    replace_once(path, 'pub mod ui_font;', 'pub mod ui_font;\nmod oldnewios_traits;')
    replace_once(path, '        ui_font::CLASSES,',
                 '        ui_font::CLASSES,\n        oldnewios_traits::CLASSES,\n        ui_view::oldnewios_backdrop::CLASSES,')
    path = destination / 'src/frameworks/uikit/ui_view.rs'
    replace_once(path, '    root_view_controller: id,',
                 '    root_view_controller: id,\n    tint_color: id,\n    trait_snapshot: id,')
    replace_once(path, '            root_view_controller: nil,',
                 '            root_view_controller: nil,\n            tint_color: nil,\n            trait_snapshot: nil,')
    replace_once(path, '        layer, subviews, gesture_recognizers,',
                 '        layer, subviews, gesture_recognizers, tint_color, trait_snapshot,')
    replace_once(path, '    release(env, layer);',
                 '    release(env, tint_color);\n    release(env, trait_snapshot);\n    release(env, layer);')
    with path.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\npub(crate) mod oldnewios_backdrop;\n')
        stream.write('\nmod oldnewios_traits;\n')
    replace_once(path, '- (id)superview {', '''- (id)traitCollection { oldnewios_traits::collection(env,this) }
- (())traitCollectionDidChange:(id)_previous { }
- (id)tintColor {
    let host = env.objc.borrow::<UIViewHostObject>(this);
    let (color, parent) = (host.tint_color, host.superview);
    if color != nil { color }
    else if parent != nil { msg![env;parent tintColor] }
    else { msg_class![env;UIColor colorWithRed:0.0f32 green:(122.0f32/255.0) blue:1.0f32 alpha:1.0f32] }
}
- (())setTintColor:(id)color {
    retain(env, color);
    let old = std::mem::replace(&mut env.objc.borrow_mut::<UIViewHostObject>(this).tint_color, color);
    release(env, old);
    () = msg![env;this tintColorDidChange];
    () = msg![env;this setNeedsDisplay];
}
- (())tintColorDidChange { }
- (bool)isDescendantOfView:(id)view {
    let mut current = this;
    while current != nil {
        if current == view { return true; }
        current = env.objc.borrow::<UIViewHostObject>(current).superview;
    }
    false
}
- (id)superview {''')
    path = destination / 'src/frameworks/uikit/ui_view_controller.rs'
    replace_once(path, '- (id)view {',
                 '''- (id)traitCollection { super::oldnewios_traits::controller_traits(env,this) }
- (())traitCollectionDidChange:(id)_previous { }
- (id)overrideTraitCollectionForChildViewController:(id)child {oldnewios_containment::trait_override(env,this,child)}
- (())setOverrideTraitCollection:(id)traits forChildViewController:(id)child {oldnewios_containment::set_trait_override(env,this,child,traits);}

- (id)view {''')
    path = destination / 'src/frameworks/uikit/ui_screen.rs'
    replace_once(path, 'env.window().device_family().portrait_size()', 'env.window().screen_size()')
    replace_once(path, '- (CGRect)bounds {',
                 '- (id)traitCollection { super::oldnewios_traits::resolved(env) }\n\n- (CGRect)bounds {')
