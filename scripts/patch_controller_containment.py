"""Connect UIKit child ownership and the manual appearance API to real callbacks."""


def apply(root, replace_once):
    import re
    path = root/'src/frameworks/uikit/ui_view_controller.rs'
    replace_once(path, 'pub mod ui_navigation_controller;',
                 'pub mod ui_navigation_controller;\nmod oldnewios_containment;')
    replace_once(path, 'pub(crate) struct UIViewControllerHostObject {',
                 'pub(crate) struct UIViewControllerHostObject {\n    containment: oldnewios_containment::State,')
    replace_once(path, '- (())dealloc {',
                 '- (())dealloc {\n    oldnewios_containment::dispose(env,this);')
    replace_once(path, '''- (id)childViewControllers {
    msg_class![env; NSArray new]
}''', '''- (id)childViewControllers { oldnewios_containment::children(env,this) }''')
    replace_once(path, '''- (())addChildViewController:(id)_child {
    log_dbg!("[(UIViewController*){:?} addChildViewController:]", this);
}''', '''- (())addChildViewController:(id)child { oldnewios_containment::add(env,this,child) }''')
    replace_once(path, '''- (())removeFromParentViewController {
    log_dbg!("[(UIViewController*){:?} removeFromParentViewController]", this);
}''', '''- (())removeFromParentViewController { oldnewios_containment::remove(env,this) }''')
    replace_once(path, '''- (())beginAppearanceTransition:(bool)_appearing animated:(bool)_animated {
    // TODO
}''', '''- (())beginAppearanceTransition:(bool)appearing animated:(bool)animated { oldnewios_containment::begin(env,this,appearing,animated) }''')
    replace_once(path, '''- (())endAppearanceTransition {
    // TODO
}''', '''- (())endAppearanceTransition { oldnewios_containment::end(env,this) }''')
    # An unset title is nil. Runtime class names are not application UI text.
    before = '''- (id)title {
    let stored_title = env.objc.borrow::<UIViewControllerHostObject>(this).title;
    if stored_title != nil {
        stored_title
    } else {
        let class: Class = msg![env; this class];
        NSStringFromClass(env, class)
    }
}'''
    replace_once(path, before, '''- (id)title { env.objc.borrow::<UIViewControllerHostObject>(this).title }''')
    # Window, modal and navigation transitions must use the same balanced API
    # as guest custom containers, so real children receive the notifications.
    for relative in ['ui_view_controller.rs', 'ui_view_controller/ui_navigation_controller.rs', 'ui_view/ui_window.rs']:
        controller = root/'src/frameworks/uikit'/relative
        source = controller.read_text(encoding='utf-8')
        source, count = re.subn(r'msg!\[env; (\w+) viewWill(Appear|Disappear):(\w+)\]',
            lambda m: f'msg![env; {m[1]} beginAppearanceTransition:{str(m[2]=="Appear").lower()} animated:{m[3]}]', source)
        assert count > 0, relative
        source = re.sub(r'msg!\[env; (\w+) viewDid(?:Appear|Disappear):\w+\]',
                        lambda m: f'msg![env; {m[1]} endAppearanceTransition]', source)
        controller.write_text(source, encoding='utf-8', newline='\n')
