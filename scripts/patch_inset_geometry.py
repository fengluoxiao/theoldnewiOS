"""Share UIKit inset ABI across scroll views, buttons and NSValue."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_geometry.rs'
    replace_once(path, 'use crate::Environment;', '''use crate::Environment;
mod oldnewios_insets;
pub use oldnewios_insets::UIEdgeInsets;
use oldnewios_insets::UIEdgeInsetsMakeWithEdges;''')
    replace_once(path, 'pub const FUNCTIONS: FunctionExports = &[',
                 'pub const FUNCTIONS: FunctionExports = &[\n    export_c_func!(UIEdgeInsetsMakeWithEdges(_, _)),')
    path = root / 'src/frameworks/uikit/ui_view/ui_scroll_view.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('#[derive(Copy, Clone, Debug, Default)]\n#[repr(C, packed)]\nstruct UIEdgeInsets')
    stop = source.index('\nimpl Default for UIScrollViewHostObject', start)
    source = source[:start] + 'use crate::frameworks::uikit::ui_geometry::UIEdgeInsets;\n' + source[stop:]
    path.write_text(source, encoding='utf-8', newline='\n')
    path = root / 'src/frameworks/uikit/ui_view/ui_control/ui_button.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('#[derive(Copy, Clone, Debug, Default)]\n#[repr(C, packed)]\npub struct UIEdgeInsets')
    stop = source.index('// MARK: - Host objects', start)
    source = source[:start] + 'pub use crate::frameworks::uikit::ui_geometry::UIEdgeInsets;\n\n' + source[stop:]
    start = source.index('// MARK: - Edge insets (Hacked')
    stop = source.index('// MARK: - Behaviour flags', start)
    methods = '// MARK: - Edge insets\n\n'
    for name, field in [('content', 'content'), ('title', 'title'), ('image', 'image')]:
        methods += f'''- (UIEdgeInsets){name}EdgeInsets {{
    env.objc.borrow::<UIButtonHostObject>(this).{field}_edge_insets
}}
- (())set{name.capitalize()}EdgeInsets:(UIEdgeInsets)insets {{
    env.objc.borrow_mut::<UIButtonHostObject>(this).{field}_edge_insets = insets;
    () = msg![env; this setNeedsLayout];
}}

'''
    source = source[:start] + methods + source[stop:]
    path.write_text(source, encoding='utf-8', newline='\n')
    path = root / 'src/frameworks/foundation/ns_value.rs'
    replace_once(path, 'pub(super) enum NSValueHostObject {', '''pub(super) enum NSValueHostObject {
    UIEdgeInsets(crate::frameworks::uikit::ui_geometry::UIEdgeInsets),''')
    replace_once(path, '+ (id)valueWithCGRect:(CGRect)value {', '''+ (id)valueWithUIEdgeInsets:(crate::frameworks::uikit::ui_geometry::UIEdgeInsets)value {
    let host_object = Box::new(NSValueHostObject::UIEdgeInsets(value));
    let new = env.objc.alloc_object(this, host_object, &mut env.mem);
    autorelease(env, new)
}

+ (id)valueWithCGRect:(CGRect)value {''')
    replace_once(path, '- (CGPoint)CGPointValue {', '''- (crate::frameworks::uikit::ui_geometry::UIEdgeInsets)UIEdgeInsetsValue {
    match env.objc.borrow::<NSValueHostObject>(this) {
        NSValueHostObject::UIEdgeInsets(value) => *value,
        _ => panic!("UIEdgeInsetsValue sent to an NSValue with another type"),
    }
}

- (CGPoint)CGPointValue {''')
    replace_once(path, '    match (host_a, b) {', '''    match (host_a, b) {
        (NSValueHostObject::UIEdgeInsets(a), NSValueHostObject::UIEdgeInsets(b)) => a == b,''')
    replace_once(path, '    let s = match env.objc.borrow::<NSValueHostObject>(this) {', '''    let s = match env.objc.borrow::<NSValueHostObject>(this) {
        NSValueHostObject::UIEdgeInsets(v) => format!("UIEdgeInsets: {:?}", v),''')
    # No pointer aliases: copy the value into the caller's buffer.
    replace_once(path, '// NSCopying implementation\n- (id)copyWithZone:', '''- (())getValue:(MutVoidPtr)buffer {
    match env.objc.borrow::<NSValueHostObject>(this) {
        NSValueHostObject::CGPoint(v) => env.mem.write(buffer.cast(), *v),
        NSValueHostObject::CGSize(v) => env.mem.write(buffer.cast(), *v),
        NSValueHostObject::CGRect(v) => env.mem.write(buffer.cast(), *v),
        NSValueHostObject::NSRange(v) => env.mem.write(buffer.cast(), NSRange { location: v.location, length: v.length }),
        NSValueHostObject::CATransform3D(v) => env.mem.write(buffer.cast(), *v),
        NSValueHostObject::UIEdgeInsets(v) => env.mem.write(buffer.cast(), *v),
    }
}
- (ConstVoidPtr)objCType {
    let encoding = match env.objc.borrow::<NSValueHostObject>(this) {
        NSValueHostObject::CGPoint(_) => "{CGPoint=ff}",
        NSValueHostObject::CGSize(_) => "{CGSize=ff}",
        NSValueHostObject::CGRect(_) => "{CGRect={CGPoint=ff}{CGSize=ff}}",
        NSValueHostObject::NSRange(_) => "{_NSRange=II}",
        NSValueHostObject::CATransform3D(_) => "{CATransform3D=ffffffffffffffff}",
        NSValueHostObject::UIEdgeInsets(_) => "{UIEdgeInsets=ffff}",
    };
    let string = crate::frameworks::foundation::ns_string::get_static_str(env, encoding);
    let pointer: ConstPtr<u8> = msg![env; string UTF8String];
    pointer.cast()
}

// NSCopying implementation
- (id)copyWithZone:''')
