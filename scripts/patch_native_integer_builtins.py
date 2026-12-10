"""Use verified stateless host arithmetic for the bundled compiler runtime."""


def apply(root, replace_once):
    math = root / 'src/libc/math.rs'
    source = math.read_text(encoding='utf-8')
    # Insert after the module documentation/import preamble, preserving Rust's
    # inner documentation placement.
    marker = 'use crate::Environment;'
    if marker not in source:
        raise RuntimeError('Missing libm Environment import')
    source = source.replace(marker, marker + '\nmod oldnewios_integer;', 1)
    for suffix, kind, ty in [('si', 'signed32', 'i32'), ('di', 'signed64', 'i64'),
                             ('usi', 'unsigned32', 'u32'), ('udi', 'unsigned64', 'u64')]:
        unsigned = suffix.startswith('u')
        width = suffix[1:] if unsigned else suffix
        for operation, index in [('div', 0), ('mod', 1)]:
            name = '__' + ('u' if unsigned else '') + operation + width + '3'
            start = source.index('fn ' + name + '(')
            end = source.index('\n}', start) + 2
            source = source[:start] + f'''fn {name}(_env: &mut Environment, a: {ty}, b: {ty}) -> {ty} {{
    oldnewios_integer::{kind}(a, b).{index}
}}''' + source[end:]
        name = '__' + ('u' if unsigned else '') + 'divmod' + width + '4'
        body = f'''fn {name}(env: &mut Environment, a: {ty}, b: {ty}, remainder: MutPtr<{ty}>) -> {ty} {{
    let (quotient, rest) = oldnewios_integer::{kind}(a, b);
    if !remainder.is_null() {{ env.mem.write(remainder, rest); }}
    quotient
}}
'''
        if 'fn ' + name + '(' in source:
            start = source.index('fn ' + name + '('); end = source.index('\n}', start) + 2
            source = source[:start] + body + source[end:]
        else:
            source += '\n' + body
            before = '    export_c_func!(__udivmodsi4(_, _, _)),'
            source = source.replace(before, before + '\n    export_c_func!(' + name + '(_, _, _)),', 1)
    math.write_text(source, encoding='utf-8', newline='\n')

    path = root / 'src/dyld.rs'
    replace_once(path, 'mod dylib_list;', 'mod dylib_list;\npub(crate) mod oldnewios_native_builtins;')
    # External relocations must retain the identity of their original provider.
    replace_once(path, '''            } else if let Some(&external_addr) = bins
                .iter()
                .filter(|_| !crate::libc::cxx_constructors::is_adapter(name))
                .flat_map(|other_bin| other_bin.exported_symbols.get(name))
                .next()
            {
                // Often used for C++ RTTI
                Ptr::from_bits(external_addr)''', '''            } else if let Some((provider, external_addr)) = bins.iter()
                .filter(|_| !crate::libc::cxx_constructors::is_adapter(name)).find_map(|image|
                image.exported_symbols.get(name).map(|&address| (image, address))) {
                let address = self.native_integer_address(mem, &provider.name, name)
                    .unwrap_or(external_addr);
                Ptr::from_bits(address)''')
    replace_once(path, '''                if let Some(&addr) = other_bin.exported_symbols.get(symbol) {
                    mem.write(ptr_ptr, Ptr::from_bits(addr));''', '''                if let Some(&addr) = other_bin.exported_symbols.get(symbol) {
                    let address = self.native_integer_address(mem, &other_bin.name, symbol).unwrap_or(addr);
                    mem.write(ptr_ptr, Ptr::from_bits(address));''')
    replace_once(path, '''            if let Some(&addr) = dylib.exported_symbols.get(symbol) {
                let (stub_function_ptr, la_symbol_ptr) =
                    link_by_restoring_stub(mem, cpu, addr, svc_pc, info.entry_size, pic_offset);''', '''            if let Some(&addr) = dylib.exported_symbols.get(symbol) {
                let address = self.native_integer_address(mem, &dylib.name, symbol).unwrap_or(addr);
                let (stub_function_ptr, la_symbol_ptr) =
                    link_by_restoring_stub(mem, cpu, address, svc_pc, info.entry_size, pic_offset);''')
    replace_once(path, '    /// Return a host function that can be called to handle an SVC instruction', '''    pub(crate) fn native_integer_address(&mut self, mem: &mut Mem, provider: &str, symbol: &str) -> Option<u32> {
        if !oldnewios_native_builtins::preferred(provider, symbol) { return None; }
        let address = self.create_proc_address_no_inval(mem, symbol).ok()?.addr_with_thumb_bit();
        if self.dynamic_lookup_trace.insert(format!("native-integer:{provider}:{symbol}")) {
            log!("[NATIVE-INTEGER-BUILTIN] provider={} symbol={} host={:#010x}", provider, symbol, address);
        }
        Some(address)
    }

    /// Return a host function that can be called to handle an SVC instruction''')
    source = path.read_text(encoding='utf-8')
    start = source.index('        if let Some(&addr) = self.non_lazy_host_functions.get(symbol) {')
    end = source.index('        // Prefer guest dylibs', start)
    cached = source[start:end]
    source = source[:start] + source[end:]
    insertion = source.index('        if let Some(&(symbol, f)) = search_host_dylibs', source.index('    fn do_lazy_link('))
    # A host implementation cached for a system library must not conceal a
    # different export owned by the application's image on a later binding.
    source = source[:insertion] + cached + source[insertion:]
    path.write_text(source, encoding='utf-8', newline='\n')
    # dlsym uses the same provider decision and keeps main-only exports literal.
    path = root / 'src/libc/dlfcn.rs'
    replace_once(path, '''        if let Some(address) = scope.into_iter()
            .find_map(|index| env.bins[index].dynamic_exports.get(&symbol_formatted).copied()) {
            trace_dynamic_lookup(env, "guest", &symbol_formatted, address, handle, caller);
            return Ptr::from_bits(address);
        }''', '''        if let Some((index, address)) = scope.into_iter().find_map(|index|
            env.bins[index].dynamic_exports.get(&symbol_formatted).copied().map(|address| (index, address))) {
            let provider = &env.bins[index].name;
            let native = if handle == RTLD_MAIN_ONLY { None } else {
                env.dyld.native_integer_address(&mut env.mem, provider, &symbol_formatted)
            };
            let address = native.unwrap_or(address);
            trace_dynamic_lookup(env, if native.is_some() {"native-integer"} else {"guest"}, &symbol_formatted, address, handle, caller);
            return Ptr::from_bits(address);
        }''')
