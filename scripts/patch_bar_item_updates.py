"""Keep the UIControl backing of a bar item in sync with its public properties."""


def apply(root, replace_once):
    path = root/'src/frameworks/uikit/ui_view/ui_control/ui_bar_button_item.rs'
    text = path.read_text(encoding='utf-8')

    def replace_body(selector, body):
        start = text.index(selector) + len(selector)
        end = text.index('\n}', start)
        replace_once(path, selector + text[start:end], selector + '\n' + body)

    replace_once(path, 'pub const CLASSES: ClassExports = objc_classes! {',
                 'mod oldnewios_item;\n\npub const CLASSES: ClassExports = objc_classes! {')
    # Initializers register exactly the same target/action pair as the setters.
    # An item with no selector is valid while a navigation bar is being built.
    bind = '        () = msg![env; this addTarget:target action:action forControlEvents:UIControlEventTouchUpInside];'
    assert text.count(bind) == 3
    for prefix, suffix in [
        ('    retain(env, target);\n\n    if target != nil {\n', '\n    }\n\n    let this: id = msg_super![env; this initWithFrame:frame];\n    if title_label'),
        ('    if target != nil {\n        retain(env, target);\n', '\n    }\n\n    let this: id = msg_super![env; this initWithFrame:frame];\n\n    if image_view'),
        ('    if target != nil {\n        retain(env, target);\n', '\n    }\n\n    let this: id = msg_super![env; this initWithFrame:frame];\n    if label'),
    ]:
        original = prefix + bind + suffix
        replace_once(path, original, original.replace(bind, '        if !action.is_null() {\n    ' + bind + '\n        }'))

    replace_body('- (SEL)action {', '''    env.objc.borrow::<UIBarButtonItemHostObject>(this).action.unwrap_or(SEL::null())''')
    replace_body('- (())setTarget:(id)target {', '''    let action = env.objc.borrow::<UIBarButtonItemHostObject>(this).action;
    oldnewios_item::bind(env, this, target, action);''')
    replace_body('- (())setAction:(SEL)action {', '''    let target = env.objc.borrow::<UIBarButtonItemHostObject>(this).target;
    oldnewios_item::bind(env, this, target, Some(action));''')
    replace_body('- (())setTitle:(id)title {', '''    oldnewios_item::set_title(env, this, title);''')
    replace_body('- (())setImage:(id)image {', '''    oldnewios_item::set_image(env, this, image);''')
    replace_body('- (())setCustomView:(id)custom_view {', '''    oldnewios_item::set_custom(env, this, custom_view);''')
    replace_once(path, '    pub image: id,', '    pub image: id,\n    image_view: id,')
    replace_once(path, '            image: nil,', '            image: nil,\n            image_view: nil,')
    replace_once(path, '    host.custom_view = image_view;', '    host.image_view = image_view;')
    for selector in ['- (CGSize)sizeThatFits:(CGSize)size {', '- (())layoutSubviews {']:
        start = text.index(selector)
        old = text[start:text.index('(host.custom_view, host.label)', start) + len('(host.custom_view, host.label)')]
        replace_once(path, old, selector + '\n    let (custom_view, label) = {\n'
                     '        let host = env.objc.borrow::<UIBarButtonItemHostObject>(this);\n'
                     '        (if host.custom_view != nil { host.custom_view } else { host.image_view }, host.label)')
    replace_body('- (())dealloc {', '''    // Super still needs the original view, layer, children and control state.
    let h = env.objc.borrow_mut::<UIBarButtonItemHostObject>(this);
    let owned = [h.title, h.image, h.image_view, h.target, h.label, h.custom_view];
    for value in owned { release(env, value); }
    msg_super![env; this dealloc]''')
