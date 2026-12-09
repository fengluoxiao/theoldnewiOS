"""Expose callable, immutable host IMP snapshots through the normal ABI bridge."""


def apply(root, replace_once):
    path = root / 'src/objc.rs'
    replace_once(path, 'mod messages;', 'mod messages;\nmod host_imps;')
    source = path.read_text(encoding='utf-8')
    start = source.index('    /// Reverse map from a synthesised `IMP` token pointer')
    end = source.index('\n}', start)
    source = source[:start] + '''    /// Callable host IMP snapshots, also used to recover host implementations
    /// when the guest installs a saved function pointer into another slot.
    pub(super) imp_tokens: HashMap<crate::mem::GuestUSize, methods::IMP>,
''' + source[end:]
    source = source.replace('            host_imp_tokens: HashMap::new(),\n', '')
    path.write_text(source, encoding='utf-8', newline='\n')
    path = root / 'src/objc/classes.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('/// Convert an [IMP] into the guest pointer')
    end = source.index('/// Convert a guest `IMP` pointer', start)
    source = source[:start] + '''/// Return a callable snapshot, stable across method replacement/swizzling.
fn imp_to_guest_ptr(env: &mut crate::Environment, _cls: Class, _sel: SEL, imp: IMP) -> ConstVoidPtr {
    super::host_imps::to_guest_ptr(env, imp)
}

''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')

    # NSObject's convenience selectors must expose the same actual IMP as the
    # C runtime API. Returning objc_msgSend loses struct-return ABI and makes
    # cached pointers change meaning after a method is replaced.
    path = root / 'src/frameworks/foundation/ns_object.rs'
    source = path.read_text(encoding='utf-8')
    for signature, body in [
        ('+ (u32)instanceMethodForSelector:(SEL)_selector {',
         '    crate::objc::class_getMethodImplementation(env, this, _selector).to_bits()'),
        ('- (u32)methodForSelector:(SEL)selector {',
         '    let class = crate::objc::ObjC::read_isa(this, &env.mem);\n'
         '    crate::objc::class_getMethodImplementation(env, class, selector).to_bits()'),
    ]:
        start = source.index(signature)
        end = source.index('\n}', start) + 2
        source = source[:start] + signature + '\n' + body + '\n}' + source[end:]
    marker = '+ (u32)instanceMethodForSelector:(SEL)_selector {'
    source = source.replace(marker, ''' + (u32)methodForSelector:(SEL)selector {
    let meta_class = crate::objc::ObjC::read_isa(this, &env.mem);
    crate::objc::class_getMethodImplementation(env, meta_class, selector).to_bits()
}

'''.lstrip() + marker)
    path.write_text(source, encoding='utf-8', newline='\n')
