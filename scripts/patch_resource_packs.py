"""Mount imported framework data at its original guest paths, never host paths."""

def apply(root, replace_once):
    replace_once(root/'src/fs.rs', 'mod bundle;', 'mod bundle;\npub(crate) mod resource_pack;')
    replace_once(root/'src/lib.rs', 'mod fs;', 'mod fs;\npub use fs::resource_pack::import_pack as import_resource_pack;')
    # Local/system Library roots are not the application's user Library. The
    # original media UI asks Foundation for the local domain before its manifest.
    replace_once(root/'src/frameworks/foundation/ns_file_manager.rs',
                 '    // Only user domain supported for now', '''    if directory == NSLibraryDirectory {
        let mut paths = Vec::new();
        for (mask, path) in [
            (NSUserDomainMask, env.fs.home_directory().join("Library").as_str().to_owned()),
            (NSLocalDomainMask, "/Library".to_owned()),
            (NSSystemDomainMask, "/System/Library".to_owned()),
        ] {
            if domain_mask & mask != 0 { paths.push(ns_string::from_rust_string(env, path)); }
        }
        let result = ns_array::from_vec(env, paths);
        return autorelease(env, result);
    }
    // Only user domain supported for other directories for now''')
    replace_once(root/'src/fs.rs', '        log_dbg!("Initial filesystem layout: {:#?}", root);', '''        let mut root = root;
        if let Some(source) = std::env::var_os("OLDNEWIOS_RESOURCE_ROOT") {
            match resource_pack::mount(&mut root, Path::new(&source)) {
                Ok(()) => log!("[RESOURCE-PACK] mounted read-only Library/System resources"),
                Err(error) => log!("[RESOURCE-PACK] mount failed: {}", error),
            }
        }
        log_dbg!("Initial filesystem layout: {:#?}", root);''')
    entry=root/'platform/ios/rust-entry/src/lib.rs'
    with entry.open('a',encoding='utf-8') as f:
        f.write('''
#[no_mangle]
pub unsafe extern "C" fn oldnewios_import_resource_pack(source: *const c_char, destination: *const c_char,
    error: *mut c_char, capacity: usize) -> i32 {
    let result = std::panic::catch_unwind(|| {
        if source.is_null() || destination.is_null() { return Err("Missing resource path".to_owned()); }
        let source = CStr::from_ptr(source).to_str().map_err(|e| e.to_string())?;
        let destination = CStr::from_ptr(destination).to_str().map_err(|e| e.to_string())?;
        touchHLE::import_resource_pack(std::path::Path::new(source), std::path::Path::new(destination))
    }).unwrap_or_else(|_| Err("Resource import failed unexpectedly".to_owned()));
    match result {
        Ok(count) => count as i32,
        Err(message) => {
            if !error.is_null() && capacity > 0 {
                let length = message.len().min(capacity - 1);
                std::ptr::copy_nonoverlapping(message.as_ptr(), error.cast(), length);
                *error.add(length) = 0;
            }
            -1
        }
    }
}
''')
