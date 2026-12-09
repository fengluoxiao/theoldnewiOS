"""Install NIB window roots only after the complete object graph is wired."""


def apply(root, replace_once):
    window = root / 'src/frameworks/uikit/ui_view/ui_window.rs'
    replace_once(window, 'use std::collections::HashMap;',
                 'use std::collections::HashMap;\npub(crate) mod oldnewios_nib_root;')
    replace_once(window, '    pub key_window: Option<id>,',
                 '    pub key_window: Option<id>,\n'
                 '    nib_depth: usize,\n    nib_root_windows: Vec<id>,')
    replace_once(window, '- (())setRootViewController:(id)view_controller {',
                 '- (())setRootViewController:(id)view_controller {\n'
                 '    if oldnewios_nib_root::defer(env, this, view_controller) { return; }')
    nib = root / 'src/frameworks/uikit/ui_nib.rs'
    module = 'crate::frameworks::uikit::ui_view::ui_window::oldnewios_nib_root'
    replace_once(nib, '    let objects_key = get_static_str(env, "UINibObjectsKey");',
                 f'    {module}::begin(env);\n'
                 '    let objects_key = get_static_str(env, "UINibObjectsKey");')
    replace_once(nib, '    Ok(unarchiver)', f'    {module}::finish(env);\n    Ok(unarchiver)')
