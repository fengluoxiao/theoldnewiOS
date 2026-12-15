"""Preserve the receiving UIButton subclass in its inherited factory."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_view/ui_control/ui_button.rs'
    replace_once(path, '''+ (id)buttonWithType:(UIButtonType)button_type {
    let button: id = msg_class![env; UIButton alloc];''',
                 '''+ (id)buttonWithType:(UIButtonType)button_type {
    let button: id = msg![env; this alloc];''')
