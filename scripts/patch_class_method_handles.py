"""Return real opaque Method handles for metaclass lookup, just like instances."""


def apply(root, replace_once):
    path = root / 'src/objc/classes.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('pub fn class_getClassMethod(')
    end = source.index('\npub fn objc_retain(', start)
    source = source[:start] + '''pub fn class_getClassMethod(
    env: &mut crate::Environment,
    cls: Class,
    name: SEL,
) -> ConstVoidPtr {
    if cls.is_null() || name.is_null() {
        return ConstVoidPtr::null();
    }
    // Class methods are instance methods on the metaclass. Reuse the same
    // defining-class walk and stable (class, selector) handles, so every
    // method_* API can consume the result and mutate the actual method table.
    let metaclass = crate::objc::ObjC::read_isa(cls, &env.mem);
    class_getInstanceMethod(env, metaclass, name)
}
''' + source[end:]
    source = source.replace('''/// In touchHLE's simplified runtime the returned "Method" value is the
/// class pointer itself (matching what `class_getInstanceMethod` returns).
/// Class methods live on the metaclass, so we resolve the metaclass first
/// and then walk its chain looking for the selector.''', '''/// Returns the same stable opaque Method handle as instance-method lookup
/// on the metaclass, including methods inherited from a superclass.''')
    path.write_text(source, encoding='utf-8', newline='\n')
