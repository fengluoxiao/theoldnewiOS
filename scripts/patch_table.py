"""Defer the initial UITableView data-source query until its layout pass."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/uikit/ui_view/ui_table_view.rs'
    replace_once(path, '''    env.objc.borrow_mut::<UITableViewHostObject>(this).data_source = data_source;
    maybe_auto_reload(env, this);''', '''    let host = env.objc.borrow_mut::<UITableViewHostObject>(this);
    host.data_source = data_source;
    host.auto_reloaded = false;
    () = msg![env; this setNeedsLayout];''')
    for property in ['Frame', 'Bounds']:
        value = property.lower()
        replace_once(path, f'''    () = msg_super![env; this set{property}:{value}];
    maybe_auto_reload(env, this);''', f'''    () = msg_super![env; this set{property}:{value}];
    () = msg![env; this setNeedsLayout];''')
    # UITableViewCell has a separate layout override earlier in this file.
    marker = '- (id)initWithFrame:(CGRect)frame style:(i32)_style {'
    replace_once(path, marker, '''
- (())layoutSubviews {
    () = msg_super![env; this layoutSubviews];
    maybe_auto_reload(env, this);
}
''' + marker)
    replace_once(path, '- (())reloadData {', '''- (())reloadData {
    env.objc.borrow_mut::<UITableViewHostObject>(this).auto_reloaded = true;''')
    with path.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\n#[cfg(test)]\npub(crate) mod oldnewios_table_tests;\n')
    root = destination / 'src/frameworks/uikit.rs'
    replace_once(root, '        ui_view::ui_table_view::CLASSES,',
                 '        ui_view::ui_table_view::CLASSES,\n        #[cfg(test)]\n        ui_view::ui_table_view::oldnewios_table_tests::CLASSES,')
