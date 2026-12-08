"""Keep a bundle's secondary Data lookup relative to its resource root."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/foundation/ns_bundle.rs'
    replace_once(path, '''    let data_component = ns_string::get_static_str(env, "Data");
    let data_path: id = msg![env; path stringByAppendingPathComponent:data_component];
    let data_path: id = msg![env; data_path stringByAppendingPathComponent:name];
    let data_path_exists: bool = msg![env; file_manager fileExistsAtPath:data_path];
    log!(
        "NSBundle resource lookup: {:?} missing, Unity Data fallback {:?} exists={}",
        path,
        data_path,
        data_path_exists
    );''', '''    let data_component = ns_string::get_static_str(env, "Data");
    let resource_root: id = msg![env; bundle resourcePath];
    let mut data_path: id = msg![env; resource_root stringByAppendingPathComponent:data_component];
    if lproj != nil {
        data_path = msg![env; data_path stringByAppendingPathComponent:lproj];
    }
    if directory != nil {
        data_path = msg![env; data_path stringByAppendingPathComponent:directory];
    }
    data_path = msg![env; data_path stringByAppendingPathComponent:name];
    if extension != nil && !ns_string::to_rust_string(env, extension).is_empty() {
        data_path = msg![env; data_path stringByAppendingPathExtension:extension];
    }
    let data_path_exists: bool = msg![env; file_manager fileExistsAtPath:data_path];
    // Record actual paths rather than guest object addresses so a missing
    // archive can be distinguished from a missing optional image.
    let requested_path = ns_string::to_rust_string(env, path).into_owned();
    let alternate_path = ns_string::to_rust_string(env, data_path).into_owned();
    log!(
        "NSBundle resource lookup: {:?} missing, Data fallback {:?} exists={}",
        requested_path,
        alternate_path,
        data_path_exists
    );''')
