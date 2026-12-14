"""Retry a controller's pending presentation once a host window is visible."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/uikit/ui_view_controller.rs'
    replace_once(path, 'pub mod ui_navigation_controller;',
                 'pub mod ui_navigation_controller;\npub(crate) mod oldnewios_modal;')
    replace_once(path, '    presented_view_controller: id,',
                 '    presented_view_controller: id,\n    presentation_pending: Option<bool>,\n    presentation_completion: id,')
    replace_once(path, '''                completion:(id)_completion {
    msg![env; this presentModalViewController:vc animated:animated]
}''', '''                completion:(id)completion {
    oldnewios_modal::present(env, this, vc, animated, completion);
}''')
    replace_once(path, '''                         completion:(id)_completion {
    msg![env; this dismissModalViewControllerAnimated:animated]
}''', '''                         completion:(id)completion {
    oldnewios_modal::dismiss(env, this, animated, completion);
}''')
    replace_once(path, '''        release(env, old_modal);''',
                 '''        if old_modal != modal_vc {
            oldnewios_modal::forget(env, this);
            env.objc.borrow_mut::<UIViewControllerHostObject>(old_modal).presenting_view_controller = nil;
        }
        release(env, old_modal);''')
    replace_once(path, '- (())dealloc {', '- (())dealloc {\n    oldnewios_modal::forget(env, this);')
    replace_once(path, '- (())dismissModalViewControllerAnimated:(bool)animated {',
                 '- (())dismissModalViewControllerAnimated:(bool)animated {\n    oldnewios_modal::forget(env, this);')
    before='''    if window == nil {
        log!(
            "WARNING: presentModalViewController: no window found for {:?}",'''
    replace_once(path, before, '''    if window == nil {
        oldnewios_modal::enqueue(env, this, animated);
        log!(
            "Presentation deferred until a window is visible for {:?}",''')
    replace_once(path, '    () = msg![env; modal_vc viewWillAppear:animated];',
                 '    oldnewios_modal::forget(env, this);\n    () = msg![env; modal_vc viewWillAppear:animated];')
    root = destination / 'src/frameworks/uikit.rs'
    replace_once(root, '    ui_responder: ui_responder::State,',
                 '    ui_responder: ui_responder::State,\n    pending_modal: ui_view_controller::oldnewios_modal::State,')
    layout = destination / 'src/frameworks/uikit/ui_view/oldnewios_layout.rs'
    replace_once(layout, 'pub(crate) fn flush(env: &mut Environment) {',
                 'pub(crate) fn flush(env: &mut Environment) {\n    crate::frameworks::uikit::ui_view_controller::oldnewios_modal::flush(env);')
