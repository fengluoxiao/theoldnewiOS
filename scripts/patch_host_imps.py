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
