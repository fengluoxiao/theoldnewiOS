"""Preserve container sizes and observable UIKit geometry for all applications."""


def apply(root, replace_once):
    import re
    controller=root/'src/frameworks/uikit/ui_view_controller.rs'
    replace_once(controller,'''- (())setValue:(id)value forKey:(id)key {
    let key_str = to_rust_string(env, key);
    if key_str == "view" {
        () = msg![env; this setView:value];
    } else {
        () = msg_super![env; this setValue:value forKey:key];
    }
}''','')
    replace_once(controller, '''    // Return zero — the caller (UIPopoverController) uses a default size when
    // this is zero.
    CGSize { width: 0.0, height: 0.0 }''',
                 '    oldnewios_containment::preferred_size(env,this)')
    replace_once(controller, '''- (())setPreferredContentSize:(CGSize)_size {
    // Stub — we don't render popovers, so we just swallow the value.
}''', '''- (())setPreferredContentSize:(CGSize)size {oldnewios_containment::set_preferred_size(env,this,size);}
- (id)viewIfLoaded {env.objc.borrow::<UIViewControllerHostObject>(this).view}
- (())loadViewIfNeeded {
    if env.objc.borrow::<UIViewControllerHostObject>(this).view == nil {
        let _:id = msg![env;this view];
    }
}
- (())loadViewIfRequired { () = msg![env;this loadViewIfNeeded]; }
- (id)_existingView {env.objc.borrow::<UIViewControllerHostObject>(this).view}
- (id)contentScrollView {oldnewios_containment::content_scroll_view(env,this)}
- (())preferredContentSizeDidChangeForChildContentContainer:(id)_child {
    let view=env.objc.borrow::<UIViewControllerHostObject>(this).view;
    if view!=nil{()=msg![env;view setNeedsLayout];}
}''')
    # KVC/KVO transports geometry as NSValue, never an object interpreted from
    # ARM32 float registers. The actual typed setters still own all mutations.
    for relative,anchor,properties in [
        ('ui_view_controller.rs','- (CGSize)preferredContentSize {',
         [('preferredContentSize','CGSize','CGSize')]),
        ('ui_view.rs','- (bool)isHidden {',
         [('frame','CGRect','CGRect'),('bounds','CGRect','CGRect'),('center','CGPoint','CGPoint')]),
        ('ui_view/ui_scroll_view.rs','- (id)delegate {',
         [('contentSize','CGSize','CGSize'),('contentOffset','CGPoint','CGPoint'),
          ('contentInset','UIEdgeInsets','UIEdgeInsets')]),
    ]:
        path=root/'src/frameworks/uikit'/relative
        source=path.read_text(encoding='utf-8')
        declaration=re.search(r'use crate::objc::\{([^}]+)\};',source)
        assert declaration,relative
        names=[name.strip() for name in declaration[1].split(',') if name.strip()]
        for macro in ['msg_class','msg_super']:
            if macro not in names:names.append(macro)
        replace_once(path,declaration[0],'use crate::objc::{'+', '.join(names)+'};')
        methods='''- (id)valueForKey:(id)key {
    let name=crate::frameworks::foundation::ns_string::to_rust_string(env,key).into_owned();
    match name.as_str(){
'''
        for name,kind,encoding in properties:
            methods+=f'        "{name}"=>{{let v:{kind}=msg![env;this {name}];msg_class![env;NSValue valueWith{encoding}:v]}},\n'
        methods+='''        _=>msg_super![env;this valueForKey:key]
    }
}
- (())setValue:(id)value forKey:(id)key {
    let name=crate::frameworks::foundation::ns_string::to_rust_string(env,key).into_owned();
    match name.as_str(){
'''
        if relative=='ui_view_controller.rs':
            methods+='        "view"=>{()=msg![env;this setView:value];},\n'
        for name,kind,encoding in properties:
            setter=name[0].upper()+name[1:]
            methods+=f'        "{name}"=>{{if value==nil{{()=msg![env;this setNilValueForKey:key];return;}}let v:{kind}=msg![env;value {encoding}Value];()=msg![env;this set{setter}:v];}},\n'
        methods+='''        _=>{()=msg_super![env;this setValue:value forKey:key];}
    }
}
'''
        replace_once(path,anchor,methods+anchor)
    scroll=root/'src/frameworks/uikit/ui_view/ui_scroll_view.rs'
    replace_once(scroll, '    content_inset: UIEdgeInsets,', '''    content_inset: UIEdgeInsets,
    scroll_inset: UIEdgeInsets,
    indicator_inset: UIEdgeInsets,
    automatic_content_offset: bool,''')
    replace_once(scroll, '            content_inset: UIEdgeInsets::default(),',
                 '''            content_inset: UIEdgeInsets::default(),
            scroll_inset: UIEdgeInsets::default(),
            indicator_inset: UIEdgeInsets::default(),
            automatic_content_offset: true,''')
    replace_once(scroll, '- (UIEdgeInsets)contentInset {', '''- (UIEdgeInsets)scrollIndicatorInsets {
    env.objc.borrow::<UIScrollViewHostObject>(this).indicator_inset
}
- (())setScrollIndicatorInsets:(UIEdgeInsets)inset {
    env.objc.borrow_mut::<UIScrollViewHostObject>(this).indicator_inset = inset;
}
- (bool)_isAutomaticContentOffsetAdjustmentEnabled {
    env.objc.borrow::<UIScrollViewHostObject>(this).automatic_content_offset
}
- (())_setAutomaticContentOffsetAdjustmentEnabled:(bool)enabled {
    env.objc.borrow_mut::<UIScrollViewHostObject>(this).automatic_content_offset = enabled;
}
- (UIEdgeInsets)_contentScrollInset {
    env.objc.borrow::<UIScrollViewHostObject>(this).scroll_inset
}
- (())_setContentScrollInset:(UIEdgeInsets)inset {
    let h = env.objc.borrow_mut::<UIScrollViewHostObject>(this);
    if h.scroll_inset == inset { return; }
    let old = std::mem::replace(&mut h.scroll_inset, inset);
    let public = h.content_inset;
    let offset = h.content_offset;
    if h.automatic_content_offset {
        let mut adjusted = offset;
        if offset.y == -(public.top + old.top) { adjusted.y = -(public.top + inset.top); }
        if offset.x == -(public.left + old.left) { adjusted.x = -(public.left + inset.left); }
        if adjusted != offset { () = msg![env;this setContentOffset:adjusted]; }
    }
    () = msg![env;this setNeedsLayout];
}
- (UIEdgeInsets)contentInset {''')
    for key,kind,field,argument in [('contentSize','CGSize','content_size','size'),
                                  ('contentInset','UIEdgeInsets','content_inset','inset')]:
        setter=key[0].upper()+key[1:]
        before=f'''- (())set{setter}:({kind}){argument} {{
    env.objc.borrow_mut::<UIScrollViewHostObject>(this).{field} = {argument};
}}'''
        after=f'''- (())set{setter}:({kind}){argument} {{
    if env.objc.borrow::<UIScrollViewHostObject>(this).{field}=={argument}{{return;}}
    let key=crate::frameworks::foundation::ns_string::get_static_str(env,"{key}");
    ()=msg![env;this willChangeValueForKey:key];
    env.objc.borrow_mut::<UIScrollViewHostObject>(this).{field}={argument};
    ()=msg![env;this didChangeValueForKey:key];
    ()=msg![env;this setNeedsLayout];
'''
        if key=='contentInset':
            after+='''    let delegate:id=msg![env;this delegate];
    if delegate!=nil&&env.objc.object_has_method_named(&env.mem,delegate,"scrollViewDidChangeContentInset:") {
        ()=msg![env;delegate scrollViewDidChangeContentInset:this];
    }
'''
        replace_once(scroll,before,after+'}')
    replace_once(scroll, '''    let previous=env.objc.borrow::<UIScrollViewHostObject>(this).content_offset;''',
                 '''    let previous=env.objc.borrow::<UIScrollViewHostObject>(this).content_offset;
    let key=crate::frameworks::foundation::ns_string::get_static_str(env,"contentOffset");
    if previous!=offset{()=msg![env;this willChangeValueForKey:key];}''')
    replace_once(scroll,'    if previous!=offset {','    if previous!=offset {\n        ()=msg![env;this didChangeValueForKey:key];')
    replace_once(scroll, '''    let host = env.objc.borrow_mut::<UIScrollViewHostObject>(this);
    host.content_inset = UIEdgeInsets { top, left, bottom, right };''',
                 '''    let inset=UIEdgeInsets{top,left,bottom,right};
    ()=msg![env;this setContentInset:inset];''')
