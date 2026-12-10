"""Match UIColor drawing-state methods across callers, with no game exceptions."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_color.rs'
    replace_once(path, '''- (())set {
    msg![env; this setFill]
}''', '''- (())set {
    () = msg![env; this setFill];
    () = msg![env; this setStroke];
}''')
    replace_once(path, '''    assert_ne!(context, nil);
    let (r, g, b, a) = get_rgba(&env.objc, this);''', '''    // UIKit drawing methods change the current context, if there is one.
    // With no context there is no graphics state to change; do not terminate
    // the host while a caller constructs or displays its own error UI.
    if context == nil { return; }
    let (r, g, b, a) = get_rgba(&env.objc, this);''')
