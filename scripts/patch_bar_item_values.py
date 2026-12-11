"""Preserve tab item values read by original framework-owned tab views."""


def apply(root, replace_once):
    path=root/'src/frameworks/uikit/ui_tab_bar_item.rs'
    replace_once(path,'- (id)title {', '''- (id)_internalTitle {
    env.objc.borrow::<UITabBarItemHostObject>(this).title
}

- (id)title {''')
