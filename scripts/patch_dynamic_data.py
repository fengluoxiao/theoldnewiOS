"""Give static imports and dlsym one canonical address per exported datum."""


def apply(root, replace_once):
    path = root / 'src/dyld.rs'
    replace_once(path,
        "    constants_to_link_later: Vec<(MutPtr<ConstVoidPtr>, &'static HostConstant)>,",
        "    constants_to_link_later: Vec<(MutPtr<ConstVoidPtr>, &'static str, &'static HostConstant)>,\n    host_data_symbols: HashMap<&'static str, ConstVoidPtr>,")
    replace_once(path, '            constants_to_link_later: Vec::new(),',
                 '            constants_to_link_later: Vec::new(),\n            host_data_symbols: HashMap::new(),')
    source = path.read_text(encoding='utf-8')
    before = 'Some((_, template)) = search_host_dylibs(|dylib| dylib.constant_exports,'
    assert source.count(before) == 2
    source = source.replace(before, 'Some((constant_symbol, template)) = search_host_dylibs(|dylib| dylib.constant_exports,')
    before = 'self.constants_to_link_later.push((ptr_ptr, template));'
    assert source.count(before) == 2
    source = source.replace(before, 'self.constants_to_link_later.push((ptr_ptr, *constant_symbol, template));')
    start = source.index('        for (symbol_ptr_ptr, template) in to_link {')
    end = source.index('\n    }\n\n    /// Return a host function', start)
    source = source[:start] + '''        for (slot, symbol, template) in to_link {
            let address = Self::host_data_address(env, symbol, template);
            env.mem.write(slot, address);
        }''' + source[end:]
    before = '    /// Return a host function that can be called to handle an SVC instruction'
    helper = '''    pub(crate) fn resolve_host_data(env: &mut Environment, name: &str) -> Option<ConstVoidPtr> {
        let (symbol, template) = search_host_dylibs(|dylib| dylib.constant_exports, name)?;
        Some(Self::host_data_address(env, symbol, template))
    }

    fn host_data_address(env: &mut Environment, symbol: &'static str, template: &'static HostConstant) -> ConstVoidPtr {
        if let Some(&address) = env.dyld.host_data_symbols.get(symbol) { return address; }
        let address = match template {
            HostConstant::NSString(text) => {
                let value = ns_string::get_static_str(env, text);
                env.mem.alloc_and_write(value).cast_const().cast()
            }
            HostConstant::NullPtr => {
                let value = ConstVoidPtr::null();
                env.mem.alloc_and_write(value).cast_const().cast()
            }
            HostConstant::Custom(create) => create(env),
        };
        env.dyld.host_data_symbols.insert(symbol, address);
        address
    }

'''
    assert source.count(before) == 1
    path.write_text(source.replace(before, helper + before), encoding='utf-8', newline='\n')
    path = root / 'src/libc/dlfcn.rs'
    before = '''        Err(_) => {
            // POSIX `dlsym(3)`: returning NULL for an unknown symbol'''
    replace_once(path, before, '''        Err(_) => {
            // dlsym returns a variable's ADDRESS. NSString globals therefore
            // return a pointer to a 32-bit object slot, and a NULL-valued global
            // still has a non-NULL symbol address. Do not synthesize unknowns.
            if let Some(address) = crate::dyld::Dyld::resolve_host_data(env, &symbol_formatted) {
                return address.cast_mut();
            }
            // POSIX `dlsym(3)`: returning NULL for an unknown symbol''')
