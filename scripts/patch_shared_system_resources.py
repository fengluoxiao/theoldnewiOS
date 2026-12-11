"""Mount one selected global system tree, followed by application additions."""


def apply(root, replace_once):
    replace_once(root/'src/lib.rs', 'pub use fs::resource_pack::import_pack as import_resource_pack;',
                 'pub use fs::resource_pack::import_pack as import_resource_pack;\npub use fs::resource_pack::import_system_pack as import_system_resource_pack;')
    path=root/'src/fs.rs'
    replace_once(path, '        if let Some(source) = std::env::var_os("OLDNEWIOS_RESOURCE_ROOT") {', '''        if let Some(source)=std::env::var_os("OLDNEWIOS_SYSTEM_RESOURCE_ROOT") {
            match resource_pack::mount(&mut root,Path::new(&source)) {
                Ok(())=>log!("[SYSTEM-RESOURCE-PACK] mounted selected read-only system profile"),
                Err(error)=>log!("[SYSTEM-RESOURCE-PACK] mount failed: {}",error),
            }
        }
        if let Some(source) = std::env::var_os("OLDNEWIOS_RESOURCE_ROOT") {''')
    replace_once(path, 'match resource_pack::mount(&mut root, Path::new(&source)) {',
                 'match resource_pack::mount_additions(&mut root, Path::new(&source)) {')
    entry=root/'platform/ios/rust-entry/src/lib.rs'
    with entry.open('a',encoding='utf-8') as stream:
        stream.write('''
#[no_mangle]
pub unsafe extern "C" fn oldnewios_import_system_resource_pack(source:*const c_char,destination:*const c_char,
    error:*mut c_char,capacity:usize)->i32 {
    let result=std::panic::catch_unwind(|| {
        if source.is_null() || destination.is_null(){return Err("Missing resource path".to_owned());}
        let source=CStr::from_ptr(source).to_str().map_err(|e|e.to_string())?;
        let destination=CStr::from_ptr(destination).to_str().map_err(|e|e.to_string())?;
        touchHLE::import_system_resource_pack(std::path::Path::new(source),std::path::Path::new(destination))
    }).unwrap_or_else(|_|Err("System resource import failed unexpectedly".to_owned()));
    match result {
        Ok(count)=>count as i32,
        Err(message)=>{
            if !error.is_null() && capacity>0 {
                let length=message.len().min(capacity-1);std::ptr::copy_nonoverlapping(message.as_ptr(),error.cast(),length);*error.add(length)=0;
            }
            -1
        }
    }
}
''')
