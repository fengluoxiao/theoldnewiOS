"""Search public guest exports through an opened image's dependency scope."""


def apply(root, replace_once):
    path = root / 'src/libc/dlfcn.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('    if !is_known_library(path_str) {')
    end = source.index('    if let Some(&handle)', start)
    source = source[:start] + '''    let canonical = crate::dyld::DYLIB_LIST.iter()
        .find(|library| library.path == path_str || library.aliases.contains(&path_str))
        .map(|library| library.path.to_owned())
        .or_else(|| env.bins.iter().find(|image| image.name == path_str).map(|image| image.name.clone()));
    let Some(canonical) = canonical else {
        log!("Warning: dlopen() returning NULL for unknown or unloaded library: {}", path_str);
        return Ptr::null();
    };
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(path, '''    if is_global_scope_handle(handle) {
        let Some(scope) = guest_dynamic_scope(env, handle, caller) else {''', '''    {
        let scope = if is_global_scope_handle(handle) {
            guest_dynamic_scope(env, handle, caller)
        } else {
            Some(guest_handle_scope(env, handle))
        };
        let Some(scope) = scope else {''')
    with path.open('a', encoding='utf-8') as output:
        output.write('''
fn guest_handle_scope(env: &Environment, handle: MutVoidPtr) -> Vec<usize> {
    let Some((path, _)) = env.dyld.dynamic_library_handles.get(&handle.to_bits()) else { return Vec::new(); };
    let Some(origin) = env.bins.iter().position(|image|
        image.name == *path || image.name == path.rsplit('/').next().unwrap_or(path)) else { return Vec::new(); };
    let mut seen = std::collections::HashSet::from([origin]);
    let mut pending = std::collections::VecDeque::from([origin]);
    let mut scope = vec![origin];
    while let Some(index) = pending.pop_front() {
        for dependency in &env.bins[index].dynamic_libraries {
            if let Some(next) = env.bins.iter().position(|image|
                image.name == *dependency || image.name == dependency.rsplit('/').next().unwrap_or(dependency)) {
                if seen.insert(next) { scope.push(next); pending.push_back(next); }
            }
        }
    }
    scope
}
''')
