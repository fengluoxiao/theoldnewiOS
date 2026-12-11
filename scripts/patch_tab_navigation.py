"""Keep controller tab items and render original template image pixels."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_view_controller.rs'
    replace_once(path, '    navigation_item: id,', '    navigation_item: id,\n    tab_bar_item: id,')
    replace_once(path, '    if storyboard != nil { release(env, storyboard); }', '''    let tab_item = env.objc.borrow::<UIViewControllerHostObject>(this).tab_bar_item;
    release(env, tab_item);
    if storyboard != nil { release(env, storyboard); }''')
    replace_once(path, '''- (id)tabBarItem {
    msg_class![env; UITabBarItem new]
}

- (())setTabBarItem:(id)_item {
    // TODO
}''', '''- (id)tabBarItem {
    let item = env.objc.borrow::<UIViewControllerHostObject>(this).tab_bar_item;
    if item != nil { return item; }
    let title = env.objc.borrow::<UIViewControllerHostObject>(this).title;
    let item: id = msg_class![env;UITabBarItem alloc];
    let item: id = msg![env;item initWithTitle:title image:nil tag:0i32];
    env.objc.borrow_mut::<UIViewControllerHostObject>(this).tab_bar_item = item;
    item
}

- (())setTabBarItem:(id)item {
    retain(env, item);
    let old = std::mem::replace(&mut env.objc.borrow_mut::<UIViewControllerHostObject>(this).tab_bar_item, item);
    release(env, old);
}''')
    replace_once(path, '''    let old_title = env.objc.borrow::<UIViewControllerHostObject>(this).title;
    if old_title != nil {''', '''    // Copy before releasing the old value: self-assignment is valid.
    let title: id = msg![env;title copy];
    let old_title = env.objc.borrow::<UIViewControllerHostObject>(this).title;
    let item = env.objc.borrow::<UIViewControllerHostObject>(this).tab_bar_item;
    if item != nil {
        let current: id = msg![env;item title];
        let follows: bool = current == old_title || (current != nil && msg![env;current isEqual:old_title]);
        if follows { () = msg![env;item setTitle:title]; }
    }
    if old_title != nil {''')
    replace_once(path, '''    if title != nil {
        retain(env, title);
    }
    env.objc.borrow_mut::<UIViewControllerHostObject>(this).title = title;''', '''    env.objc.borrow_mut::<UIViewControllerHostObject>(this).title = title;''')
    path = root / 'src/frameworks/uikit/ui_view_controller/ui_navigation_controller.rs'
    replace_once(path, '- (id)delegate {', '''- (id)tabBarItem {
    // iOS 9 keeps its own item unless only the root has artwork/system identity.
    let own: id = msg_super![env;this tabBarItem];
    let image: id = msg![env;own image];
    let selected: id = msg![env;own selectedImage];
    let unselected: id = msg![env;own unselectedImage];
    let system: bool = msg![env;own isSystemItem];
    if image != nil || selected != nil || unselected != nil || system { return own; }
    let root = env.objc.borrow::<UINavigationControllerHostObject>(this).navigation_stack.first().copied();
    if let Some(root) = root {
        let item: id = msg![env;root tabBarItem];
        let image: id = msg![env;item image];
        let selected: id = msg![env;item selectedImage];
        let unselected: id = msg![env;item unselectedImage];
        let system: bool = msg![env;item isSystemItem];
        if image != nil || selected != nil || unselected != nil || system { return item; }
    }
    own
}

- (id)delegate {''')
    # Every item property must support assigning its own sole-owned object.
    path = root / 'src/frameworks/uikit/ui_tab_bar_item.rs'
    replace_once(path, '    tag: NSInteger,', '    view: id,\n    tag: NSInteger,')
    replace_once(path, '    view: id,', '    view: id,\n    unselected_image: id,\n    system_item: bool,')
    replace_once(path, '        tag: 0,', '        view: nil,\n        tag: 0,')
    replace_once(path, '        view: nil,', '        view: nil,\n        unselected_image: nil,\n        system_item: false,')
    replace_once(path, '    release(env, badge_value);', '''    release(env, badge_value);
    let unselected = env.objc.borrow::<UITabBarItemHostObject>(this).unselected_image;
    release(env, unselected);''')
    replace_once(path, '    env.objc.borrow_mut::<UITabBarItemHostObject>(this).tag = tag;\n    this', '''    env.objc.borrow_mut::<UITabBarItemHostObject>(this).tag = tag;
    env.objc.borrow_mut::<UITabBarItemHostObject>(this).system_item = true;
    this''')
    replace_once(path, '    release(env, title);\n    release(env, image);', '''    let view = env.objc.borrow::<UITabBarItemHostObject>(this).view;
    release(env, view);
    release(env, title);
    release(env, image);''')
    replace_once(path, '- (id)title {', '''- (id)view { env.objc.borrow::<UITabBarItemHostObject>(this).view }
- (bool)isSystemItem { env.objc.borrow::<UITabBarItemHostObject>(this).system_item }
- (id)unselectedImage { env.objc.borrow::<UITabBarItemHostObject>(this).unselected_image }
- (())setUnselectedImage:(id)image {
    retain(env, image);
    let old = std::mem::replace(&mut env.objc.borrow_mut::<UITabBarItemHostObject>(this).unselected_image, image);
    release(env, old);
}
- (())setView:(id)view {
    retain(env, view);
    let old = std::mem::replace(&mut env.objc.borrow_mut::<UITabBarItemHostObject>(this).view, view);
    release(env, old);
}

- (id)title {''')
    source = path.read_text(encoding='utf-8')
    for value in ['title', 'image', 'value']:
        source = source.replace(f'    release(env, old);\n    retain(env, {value});',
                                f'    retain(env, {value});\n    release(env, old);')
    path.write_text(source, encoding='utf-8', newline='\n')
    path = root / 'src/frameworks/uikit/ui_image.rs'
    replace_once(path, '- (NSInteger)leftCapWidth {', '''- (id)_flatImageWithColor:(id)color { oldnewios_template::tinted(env, this, color) }

- (NSInteger)leftCapWidth {''')
    with path.open('a', encoding='utf-8') as stream:
        stream.write('\nmod oldnewios_template;\n')
    path = root / 'src/frameworks/uikit/ui_font.rs'
    replace_once(path, '+ (id)preferredFontForTextStyle:(id)style {', '''+ (id)defaultFontForTextStyle:(id)style {
    // The renderer currently uses the default Dynamic Type category.
    msg![env;this preferredFontForTextStyle:style]
}

+ (id)preferredFontForTextStyle:(id)style {''')
