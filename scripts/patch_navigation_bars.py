"""Mount each navigation controller's own bar class and original item views."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_view_controller/ui_navigation_controller.rs'
    replace_once(path, '    navigation_bar: id,', '    navigation_bar: id,\n    navigation_bar_class: id,\n    toolbar_class: id,')
    replace_once(path, '''- (id)initWithNavigationBarClass:(id)_nav_bar_class
                    toolbarClass:(id)_toolbar_class {
    // Ignore custom classes — use standard UINavigationBar/UIToolbar.
    msg![env; this init]
}''', '''- (id)initWithNavigationBarClass:(id)nav_bar_class toolbarClass:(id)toolbar_class {
    let this:id=msg![env;this init];
    let h=env.objc.borrow_mut::<UINavigationControllerHostObject>(this);
    h.navigation_bar_class=nav_bar_class;h.toolbar_class=toolbar_class;this
}
- (())setNavigationBarClass:(id)class {oldnewios_navigation::replace_bar_class(env,this,class);}
- (id)navigationBarClass {let class=env.objc.borrow::<UINavigationControllerHostObject>(this).navigation_bar_class;if class==nil{msg_class![env;UINavigationBar class]}else{class}}
- (())loadView {()=msg_super![env;this loadView];oldnewios_navigation::layout(env,this);}
- (())viewDidLayoutSubviews {()=msg_super![env;this viewDidLayoutSubviews];oldnewios_navigation::layout(env,this);}
''')
    replace_once(path, '    let bar: id = msg_class![env; UINavigationBar alloc];', '''    let class:id=msg![env;this navigationBarClass];
    let bar: id = msg![env;class alloc];''')
    replace_once(path, '    let tb: id = msg_class![env; UIToolbar alloc];', '''    let class=env.objc.borrow::<UINavigationControllerHostObject>(this).toolbar_class;
    let class=if class==nil {msg_class![env;UIToolbar class]}else{class};
    let tb:id=msg![env;class alloc];''')
    replace_once(path, '    let _: () = msg![env; view_controller viewDidAppear:false];', '''    let _: () = msg![env; view_controller viewDidAppear:false];
    oldnewios_navigation::layout(env,this);''')
    replace_once(path, '    release(env, popped);\n    popped', '''    oldnewios_navigation::layout(env,this);
    autorelease(env,popped)''')
    replace_once(path, '    // Build return array of popped VCs.', '''    oldnewios_navigation::layout(env,this);
    // Build return array of popped VCs.''')
    for selector, name in [('bar','navigationBar'),('tb','toolbar')]:
        before=f'    let _: () = msg![env; {selector} setHidden:hidden];'
        replace_once(path,before,before+'\n    oldnewios_navigation::layout(env,this);')
    with path.open('a',encoding='utf-8',newline='\n') as stream:
        stream.write('\nmod oldnewios_navigation;\n')

    path=root/'src/frameworks/uikit/ui_navigation_bar.rs'
    replace_once(path,'    background_image: id,','    background_image: id,\n    owned_item_views: Vec<id>,\n    title_label: id,')
    replace_once(path,'        background_image: nil,','        background_image: nil,\n        owned_item_views: Vec::new(),\n        title_label: nil,')
    replace_once(path,'    release(env, items);','    oldnewios_bar::dispose(env,this);\n    release(env, items);')
    replace_once(path,'''    // delegate is weak — no release
    env.objc.dealloc_object(this, &mut env.mem)''','''    // UIView releases the backing layer and the actual item subviews.
    msg_super![env;this dealloc]''')
    replace_once(path,'- (CGSize)sizeThatFits:(CGSize)_size {', '''- (())layoutSubviews {()=msg_super![env;this layoutSubviews];oldnewios_bar::layout(env,this);}
- (CGSize)sizeThatFits:(CGSize)_size {''')
    replace_once(path,'    CGSize { width: 320.0, height: 44.0 }','    CGSize { width: _size.width, height: 44.0 }')
    for marker in [
        '    () = msg![env; items addObject:item];',
        '    () = msg![env; items removeLastObject];',
        '    env.objc.borrow_mut::<UINavigationBarHostObject>(this).bar_tint_color = color;',
        '    env.objc.borrow_mut::<UINavigationBarHostObject>(this).title_text_attributes = attrs;',
        '    env.objc.borrow_mut::<UINavigationBarHostObject>(this).background_image = image;',
    ]:
        replace_once(path,marker,marker+'\n    ()=msg![env;this setNeedsLayout];')
    replace_once(path,'''    let old_items = env.objc.borrow::<UINavigationBarHostObject>(this).items;
    release(env, old_items);
    let new_items: id = msg_class![env; NSMutableArray alloc];
    let new_items: id = msg![env; new_items initWithArray:items];
    env.objc.borrow_mut::<UINavigationBarHostObject>(this).items = new_items;''','''    oldnewios_bar::set_items(env,this,items);
    ()=msg![env;this setNeedsLayout];''')
    # The navigation item keeps a weak owner solely to invalidate presentation.
    replace_once(path,'    left_items_supplemented: bool,','    left_items_supplemented: bool,\n    owner_bar: id,')
    replace_once(path,'        left_items_supplemented: false,','        left_items_supplemented: false,\n        owner_bar: nil,')
    source=path.read_text(encoding='utf-8')
    # Item property changes must refresh an already visible bar as well.
    for field,value in [('title','title'),('title_view','view'),('left_button','item'),('right_button','item'),('left_items','items'),('right_items','items')]:
        marker=f'    env.objc.borrow_mut::<UINavigationItemHostObject>(this).{field} = {value};'
        if marker in source:
            source=source.replace(marker,marker+'\n    oldnewios_bar::invalidate_item(env,this);')
    source+='\nmod oldnewios_bar;\n'
    path.write_text(source,encoding='utf-8',newline='\n')
    path=root/'src/frameworks/uikit/ui_view_controller.rs'
    replace_once(path,'- (id)initWithNibName:(id)nib_name // NSString *','''- (id)init {msg![env;this initWithNibName:nil bundle:nil]}

- (id)initWithNibName:(id)nib_name // NSString *''')
    replace_once(path,'''    let init_title = if title != nil {
        title
    } else {
        let class: Class = msg![env; this class];
        NSStringFromClass(env, class)
    };''','''    let init_title = title;''')
    path=root/'src/frameworks/uikit/ui_view.rs'
    replace_once(path,'- (CGSize)sizeThatFits:(CGSize)size { size }','- (CGSize)sizeThatFits:(CGSize)_constraint {let bounds:CGRect=msg![env;this bounds];bounds.size}')
