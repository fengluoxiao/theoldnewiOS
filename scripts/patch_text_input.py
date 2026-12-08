"""Route native input through UIKeyInput and share text editing across UIKit."""
from pathlib import Path


def replace_method(path, signature, body):
    text = path.read_text(encoding='utf-8')
    start = text.index(signature)
    end = text.index('\n}', start) + 2
    text = text[:start] + signature + '\n' + body + '\n}' + text[end:]
    path.write_text(text, encoding='utf-8', newline='\n')


def apply(destination, replace_once):
    base = destination / 'src/frameworks/uikit'
    root = destination / 'src/frameworks/uikit.rs'
    replace_once(root, 'pub mod ui_responder;', 'pub mod ui_responder;\npub(crate) mod ui_text_input;')
    replace_once(root, '        ui_responder::CLASSES,', '        ui_responder::CLASSES,\n        ui_text_input::CLASSES,\n        #[cfg(test)]\n        ui_text_input::TEST_CLASSES,')
    text = root.read_text(encoding='utf-8')
    start = text.index('                let responder = env.framework_state.uikit.ui_responder.first_responder;', text.index('Event::TextInput(text_event) =>'))
    end = text.index('\n            }\n        }', start)
    text = text[:start] + '                ui_text_input::dispatch(env, text_event);' + text[end:]
    text = text.replace('    use crate::window::TextInputEvent;\n', '')
    root.write_text(text, encoding='utf-8', newline='\n')
    view = base / 'ui_view.rs'
    replace_once(view, '    layer: id,', '    layer: id,\n    pub(super) text_editor: super::ui_text_input::Editor,')
    replace_once(view, '            layer: nil,', '            layer: nil,\n            text_editor: Default::default(),')
    responder = base / 'ui_responder.rs'
    replace_once(responder, 'id, msg, nil,', 'id, msg, msg_super, nil,')
    replace_method(responder, '- (bool)becomeFirstResponder {', '    super::ui_text_input::claim(env, this)')
    replace_method(responder, '- (bool)resignFirstResponder {', '    super::ui_text_input::resign(env, this)')
    replace_once(responder, '// TODO: real responder implementation etc', '''- (())dealloc {
    super::ui_text_input::forget(env, this);
    msg_super![env; this dealloc]
}''')
    control = base / 'ui_view/ui_control.rs'
    replace_once(control, '@implementation UIControl: UIView', '''@implementation UIControl: UIView
- (())sendActionsForControlEvents:(UIControlEvents)events {
    send_actions(env, this, nil, events);
}''')
    field = base / 'ui_view/ui_control/ui_text_field.rs'
    replace_method(field, '- (bool)becomeFirstResponder {', '    crate::frameworks::uikit::ui_text_input::begin(env, this, crate::frameworks::uikit::ui_text_input::Kind::Field)')
    replace_method(field, '- (bool)resignFirstResponder {', '    crate::frameworks::uikit::ui_text_input::end(env, this, crate::frameworks::uikit::ui_text_input::Kind::Field)')
    replace_once(field, '- (bool)isEditing { env.objc.borrow::<UITextFieldHostObject>(this).editing }',
                 '- (bool)isEditing { env.framework_state.uikit.ui_responder.first_responder == this }')
    replace_method(field, '- (())setText:(id)text {', '''    let text_label = env.objc.borrow::<UITextFieldHostObject>(this).text_label;
    () = msg![env; text_label setText:text];
    crate::frameworks::uikit::ui_text_input::text_was_set(env, this);''')
    # Keep old public helper entry points for existing callers/tests; no second editor.
    text = field.read_text(encoding='utf-8')
    start = text.index('pub fn handle_text(')
    end = text.index('\n#[cfg(test)]', start)
    text = text[:start] + '''pub fn handle_text(env: &mut Environment, field: id, text: String) {
    let value = ns_string::from_rust_string(env, text);
    () = msg![env; field insertText:value];
    release(env, value);
}
pub fn handle_backspace(env: &mut Environment, field: id) {
    () = msg![env; field deleteBackward];
}
pub fn handle_return(env: &mut Environment, field: id) {
    let value = ns_string::get_static_str(env, "\\n");
    () = msg![env; field insertText:value];
}
''' + text[end:]
    field.write_text(text, encoding='utf-8', newline='\n')
    text_view = base / 'ui_view/ui_scroll_view/ui_text_view.rs'
    replace_once(text_view, '            editable: false,', '            editable: true,')
    replace_once(text_view, '    release(env, old_text);\n    update_scroll(env,this);',
                 '    release(env, old_text);\n    crate::frameworks::uikit::ui_text_input::text_was_set(env, this);\n    update_scroll(env,this);')
    replace_once(text_view, '- (())setEditable:(bool)editable { env.objc.borrow_mut::<UITextViewHostObject>(this).editable = editable; }', '''- (())setEditable:(bool)editable {
    if !editable {
        let resigned = crate::frameworks::uikit::ui_text_input::end(env, this, crate::frameworks::uikit::ui_text_input::Kind::View);
        if !resigned { return; }
    }
    env.objc.borrow_mut::<UITextViewHostObject>(this).editable = editable;
}''')
    search = base / 'ui_search_bar.rs'
    replace_once(search, 'struct UISearchBarHostObject {', 'struct UISearchBarHostObject {\n    superclass: super::ui_view::UIViewHostObject,')
    replace_once(search, 'impl HostObject for UISearchBarHostObject {}', 'crate::impl_HostObject_with_superclass!(UISearchBarHostObject);')
    replace_once(search, '    env.objc.borrow_mut::<UISearchBarHostObject>(this).text = text;',
                 '    env.objc.borrow_mut::<UISearchBarHostObject>(this).text = text;\n    crate::frameworks::uikit::ui_text_input::text_was_set(env, this);\n    crate::frameworks::uikit::ui_text_input::redraw(env, this);')
    replace_method(search, '- (bool)becomeFirstResponder {', '    crate::frameworks::uikit::ui_text_input::begin(env, this, crate::frameworks::uikit::ui_text_input::Kind::Search)')
    replace_method(search, '- (bool)resignFirstResponder {', '    crate::frameworks::uikit::ui_text_input::end(env, this, crate::frameworks::uikit::ui_text_input::Kind::Search)')
    replace_method(search, '- (bool)isFirstResponder {', '    env.framework_state.uikit.ui_responder.first_responder == this')
    for path, kind in [(field, 'Field'), (text_view, 'View'), (search, 'Search')]:
        methods = (Path(__file__).parent / 'text_input_methods.inc').read_text(encoding='utf-8').replace('$KIND', kind)
        if kind != 'Field':
            methods += '''
- (bool)hasText {
    crate::frameworks::uikit::ui_text_input::length(env, this) != 0
}
- (bool)canBecomeFirstResponder {
    crate::frameworks::uikit::ui_text_input::can_edit(env, this, crate::frameworks::uikit::ui_text_input::Kind::$KIND)
}
- (())touchesBegan:(id)_touches withEvent:(id)_event {
    let _: bool = crate::objc::msg![env; this becomeFirstResponder];
}
'''.replace('$KIND', kind)
        if kind == 'View':
            methods += '''
- (bool)becomeFirstResponder {
    crate::frameworks::uikit::ui_text_input::begin(env, this, crate::frameworks::uikit::ui_text_input::Kind::View)
}
- (bool)resignFirstResponder {
    crate::frameworks::uikit::ui_text_input::end(env, this, crate::frameworks::uikit::ui_text_input::Kind::View)
}
'''
        if kind == 'Search':
            methods += '''
- (())drawRect:(CGRect)_rect {
    crate::frameworks::uikit::ui_text_input::draw_search(env, this);
}
'''
        replace_once(path, '\n@end', '\n' + methods + '\n@end')
