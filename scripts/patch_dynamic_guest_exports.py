"""Resolve public guest code and data from global dlsym scopes, without recompiling them."""


def apply(root, replace_once):
    path = root / 'src/mach_o.rs'
    replace_once(path, '    pub exported_symbols: HashMap<String, u32>,', '''    pub exported_symbols: HashMap<String, u32>,
    /// Public dynamic exports; local/private symbols remain available only
    /// to the existing internal/static linker map above.
    pub dynamic_exports: HashMap<String, u32>,''')
    replace_once(path, '        let mut exported_symbols = HashMap::new();',
                 '        let mut exported_symbols = HashMap::new();\n        let mut dynamic_exports = HashMap::new();')
    replace_once(path, '                        for symbol in symbols {',
                 '                        for (symbol_index, symbol) in symbols.enumerate() {')
    replace_once(path, '                                exported_symbols.insert(name.to_string(), slide + entry);', '''                                exported_symbols.insert(name.to_string(), slide + entry);
                                // n_type is byte4 in both nlist layouts. N_EXT
                                // must be set and N_PEXT must be clear. Never
                                // expose local metadata solely because its
                                // name exists in the ordinary symbol table.
                                let stride = if is_64bit { 16 } else { 12 };
                                let flags = bytes.get(symoff as usize + symbol_index * stride + 4).copied().unwrap_or(0);
                                if flags & 0x11 == 0x01 {
                                    dynamic_exports.insert(name.to_string(), slide + entry);
                                }''')
    replace_once(path, '            exported_symbols,', '            exported_symbols,\n            dynamic_exports,')
    path = root / 'src/dyld.rs'
    replace_once(path, '    non_lazy_host_functions: HashMap<&\'static str, GuestFunction>,', '''    non_lazy_host_functions: HashMap<&'static str, GuestFunction>,
    pub(crate) dynamic_lookup_trace: std::collections::HashSet<String>,
    pub(crate) dynamic_library_handles: HashMap<u32, (String, u32)>,
    pub(crate) dynamic_library_paths: HashMap<String, u32>,
    pub(crate) next_dynamic_library_handle: u32,''')
    replace_once(path, '            non_lazy_host_functions: HashMap::new(),',
                 '''            non_lazy_host_functions: HashMap::new(),
            dynamic_lookup_trace: Default::default(),
            dynamic_library_handles: Default::default(),
            dynamic_library_paths: Default::default(),
            next_dynamic_library_handle: 0xd1000000,''')
    path = root / 'src/libc/dlfcn.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('    // Временная архитектура:')
    end = source.index('\n}\n', start)
    source = source[:start] + '''    // Opaque handles own the canonical image identity. The caller may
    // immediately free or reuse its path buffer after dlopen returns.
    let canonical = crate::dyld::DYLIB_LIST.iter()
        .find(|library| library.path == path_str || library.aliases.contains(&path_str))
        .unwrap().path.to_string();
    if let Some(&handle) = env.dyld.dynamic_library_paths.get(&canonical) {
        let entry = env.dyld.dynamic_library_handles.get_mut(&handle).unwrap();
        entry.1 = match entry.1.checked_add(1) { Some(count) => count, None => return Ptr::null() };
        return Ptr::from_bits(handle);
    }
    let handle = env.dyld.next_dynamic_library_handle;
    let Some(next) = handle.checked_add(4) else { return Ptr::null(); };
    env.dyld.next_dynamic_library_handle = next;
    env.dyld.dynamic_library_paths.insert(canonical.clone(), handle);
    env.dyld.dynamic_library_handles.insert(handle, (canonical, 1));
    Ptr::from_bits(handle)''' + source[end:]
    start = source.index('        let handle_path_ptr:', source.index('fn dlsym('))
    end = source.index('\n    }', start)
    source = source[:start] + '''        if !env.dyld.dynamic_library_handles.contains_key(&handle.to_bits()) {
            log!("Warning: dlsym() called with an unopened or closed library handle: {:?}", handle);
            return Ptr::null();
        }''' + source[end:]
    start = source.index('    let handle_path_ptr:', source.index('fn dlclose('))
    end = source.index('\n}\n', start)
    source = source[:start] + '''    let key = handle.to_bits();
    let Some(entry) = env.dyld.dynamic_library_handles.get_mut(&key) else { return -1; };
    entry.1 -= 1;
    if entry.1 == 0 {
        let (path, _) = env.dyld.dynamic_library_handles.remove(&key).unwrap();
        env.dyld.dynamic_library_paths.remove(&path);
    }
    0''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(path, '    let symbol_formatted = format!("_{}", symbol_str);', '''    let symbol_formatted = format!("_{}", symbol_str);
    // The application and its loaded guest libraries own real exports too.
    // Preserve the Mach-O Thumb bit for code and return raw storage for data.
    // This exposes code already shipped in the IPA; it emits no new code.
    if is_global_scope_handle(handle) {
        let count = if handle == RTLD_MAIN_ONLY { 1 } else { env.bins.len() };
        if let Some(address) = env.bins.iter().take(count)
            .find_map(|binary| binary.dynamic_exports.get(&symbol_formatted).copied()) {
            trace_dynamic_lookup(env, "guest", &symbol_formatted, address);
            return Ptr::from_bits(address);
        }
        if handle == RTLD_MAIN_ONLY {
            trace_dynamic_lookup(env, "missing-main", &symbol_formatted, 0);
            return Ptr::null();
        }
    }''')
    replace_once(path, '''            log_dbg!(
                "dlsym({}): no host-side implementation, returning NULL",''', '''            trace_dynamic_lookup(env, "missing", &symbol_formatted, 0);
            log_dbg!(
                "dlsym({}): no host-side implementation, returning NULL",''')
    source = path.read_text(encoding='utf-8')
    start = source.index('            // In particular, Mono PInvoke handlers')
    end = source.index('            trace_dynamic_lookup', start)
    source = source[:start] + '''            // Guest exports, host functions and exported host data have
            // all been searched. Do not fabricate optional entry points.
''' + source[end:]
    source += '''
fn trace_dynamic_lookup(env: &mut Environment, kind: &str, symbol: &str, address: u32) {
    let seen = &mut env.dyld.dynamic_lookup_trace;
    if seen.len() < 128 && seen.insert(format!("{kind}:{symbol}")) {
        log!("[DYNAMIC-SYMBOL] {} {} -> {:#010x}", kind, symbol, address);
    }
}
'''
    path.write_text(source, encoding='utf-8', newline='\n')
