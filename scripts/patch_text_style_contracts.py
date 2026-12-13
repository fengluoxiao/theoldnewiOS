"""Shared font factories, text metrics and navigation-item state contracts."""

def apply(root,replace_once):
    import re
    path=root/'src/frameworks/uikit/ui_font.rs'
    replace_once(path,'+ (id)boldSystemFontOfSize:(CGFloat)size {', '''+ (id)systemFontOfSize:(CGFloat)size weight:(CGFloat)weight {
    oldnewios_descriptor::weighted(env,this,size,weight,false)
}
+ (id)monospacedDigitSystemFontOfSize:(CGFloat)size weight:(CGFloat)weight {
    oldnewios_descriptor::weighted(env,this,size,weight,true)
}
+ (id)boldSystemFontOfSize:(CGFloat)size {''')
    path=root/'src/frameworks/uikit/ui_navigation_bar.rs'
    for side in ['Left','Right']:
        anchor=f'- (id){side.lower()}BarButtonItems {{'
        replace_once(path,anchor,f'''- (())set{side}BarButtonItems:(id)items animated:(bool)_animated {{
    ()=msg![env;this set{side}BarButtonItems:items];
}}
'''+anchor)
        # Clearing the array must also clear the single-item accessor/view.
        before=f'''        () = msg![env; this set{side}BarButtonItem:first];
    }}
}}'''
        after=f'''        () = msg![env; this set{side}BarButtonItem:first];
    }} else {{
        () = msg![env; this set{side}BarButtonItem:nil];
    }}
}}'''
        replace_once(path,before,after)
    source=path.read_text(encoding='utf-8')
    pattern=r'let old = env.objc.borrow::<UINavigationItemHostObject>\(this\)\.(\w+);\s+release\(env, old\);\s+retain\(env, (\w+)\);\s+env.objc.borrow_mut::<UINavigationItemHostObject>\(this\)\.\1 = \2;'
    source,count=re.subn(pattern,lambda m:f'retain(env, {m[2]});\n    let old = std::mem::replace(&mut env.objc.borrow_mut::<UINavigationItemHostObject>(this).{m[1]}, {m[2]});\n    release(env, old);',source)
    assert count==8,('navigation item setters',count)
    path.write_text(source,encoding='utf-8',newline='\n')
    path=root/'src/frameworks/uikit/ui_view_controller.rs'
    replace_once(path,'mod oldnewios_containment;','mod oldnewios_containment;\npub(crate) mod oldnewios_layout_guides;')
    replace_once(path,'    containment: oldnewios_containment::State,','    containment: oldnewios_containment::State,\n    guides: oldnewios_layout_guides::State,')
    replace_once(path,'    oldnewios_containment::dispose(env,this);','    oldnewios_layout_guides::dispose(env,this);\n    oldnewios_containment::dispose(env,this);')
    replace_once(path,'- (id)viewIfLoaded {', '''- (id)topLayoutGuide {oldnewios_layout_guides::guide(env,this,true)}
- (id)bottomLayoutGuide {oldnewios_layout_guides::guide(env,this,false)}
- (crate::frameworks::uikit::ui_geometry::UIEdgeInsets)_navigationControllerContentInsetAdjustment {oldnewios_layout_guides::adjustment(env,this)}
- (())_setNavigationControllerContentInsetAdjustment:(crate::frameworks::uikit::ui_geometry::UIEdgeInsets)value {oldnewios_layout_guides::set_adjustment(env,this,value);}
- (())_primitiveSetNavigationControllerContentInsetAdjustment:(crate::frameworks::uikit::ui_geometry::UIEdgeInsets)value {oldnewios_layout_guides::set_adjustment(env,this,value);}
- (id)viewIfLoaded {''')
    path=root/'src/frameworks/uikit.rs'
    new_symbols=re.findall(r'\("(_UIFont\w+)"',(root/'src/frameworks/uikit/ui_font/oldnewios_descriptor.rs').read_text(encoding='utf-8'))
    source=path.read_text(encoding='utf-8')
    assert all('"'+symbol+'"' not in source for symbol in new_symbols), 'Duplicate font data provider'
    replace_once(path,'HostConstant::NSString("NSCTFontWidthTrait")','HostConstant::NSString("NSCTFontProportionTrait")')
    replace_once(path,'        ui_font::CLASSES,','        ui_font::CLASSES,\n        ui_view_controller::oldnewios_layout_guides::CLASSES,')
    replace_once(path,'    constant_exports: &[','    constant_exports: &[\n        ui_font::oldnewios_descriptor::CONSTANTS,')
    path=root/'src/frameworks/uikit/ui_view/oldnewios_layout.rs'
    replace_once(path,'            () = msg![env; controller viewWillLayoutSubviews];',
                 '            crate::frameworks::uikit::ui_view_controller::oldnewios_layout_guides::update(env,controller);\n            () = msg![env; controller viewWillLayoutSubviews];')
