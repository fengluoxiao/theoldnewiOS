"""Match UIColor drawing-state methods across callers, with no game exceptions."""


def apply(root, replace_once):
    replace_once(root / 'src/frameworks/uikit/ui_view.rs',
                 '''    let cg_color: CGColorRef = msg![env; layer backgroundColor];
    msg_class![env; UIColor colorWithCGColor:cg_color]''',
                 '''    let cg_color: CGColorRef = msg![env; layer backgroundColor];
    // A view with no layer background has no UIColor. Wrapping a null
    // CGColor manufactures an invalid color object that cannot be compared.
    if cg_color == nil { return nil; }
    msg_class![env; UIColor colorWithCGColor:cg_color]''')
    path = root / 'src/frameworks/uikit/ui_color.rs'
    replace_once(path, '// MARK: - Equality / description', '''// UIColor is an immutable value, including its pattern-image reference.
- (id)copyWithZone:(NSZonePtr)_zone { retain(env, this) }

// MARK: - Equality / description''')
    replace_once(path, '''- (bool)isEqual:(id)other {
    if this == other { return true; }
    let (r1, g1, b1, a1) = get_rgba(&env.objc, this);''', '''- (bool)isEqual:(id)other {
    if this == other { return true; }
    // NSObject equality accepts arbitrary objects, including nil. Only read
    // UIColor storage after validating the argument's class hierarchy.
    if other == nil { return false; }
    let color_class = env.objc.get_known_class("UIColor", &mut env.mem);
    let is_color: bool = msg![env; other isKindOfClass:color_class];
    if !is_color { return false; }
    let (r1, g1, b1, a1) = get_rgba(&env.objc, this);''')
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
