"""Keep framework resources/localizations associated with their defining image."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/foundation/ns_bundle.rs'
    replace_once(path, '''+ (id)bundleForClass:(id)a_class {
    let image = env.bins.iter().find(|image|image.exported_symbols.iter().any(|(name,&address)|
        name.starts_with("_OBJC_CLASS_$_") && address == a_class.to_bits())).map(|image|image.name.clone());
    if let Some(image) = image {
        if let Some(end) = image.rfind(".framework/") {
            let path = ns_string::from_rust_string(env,image[..end+10].to_owned());
            let bundle:id = msg_class![env;NSBundle bundleWithPath:path];
            release(env,path);
            return bundle;
        }
    }
    msg_class![env; NSBundle mainBundle]
}''', '''+ (id)bundleForClass:(id)class {
    if class == nil { return nil; }
    // Original classes retain their metadata address in their loaded Mach-O.
    // Resolve that image, never the class name or the application/version.
    let address = class.to_bits();
    let image = env.bins.iter().find(|image| image.sections.iter().any(|section|
        address >= section.addr && address - section.addr < section.size
    )).map(|image| image.name.clone());
    if let Some(image) = image {
        if let Some((bundle, _)) = image.rsplit_once('/') {
            if bundle.ends_with(".framework") || bundle.ends_with(".bundle") || bundle.ends_with(".app") {
                let path = from_rust_string(env, bundle.to_owned());
                let result: id = msg_class![env;NSBundle bundleWithPath:path];
                release(env, path);
                return result;
            }
        }
    }
    msg_class![env;NSBundle mainBundle]
}''')
    replace_once(path, '    log!("Warning: [NSBundle bundleWithIdentifier:{}] not found", target_str);', '''    // A loaded framework is already a known bundle even before a client has
    // explicitly called bundleWithPath:. Resolve its real Info.plist identifier.
    let paths: std::collections::BTreeSet<String> = env.bins.iter().filter_map(|image|
        image.name.rfind(".framework/").map(|end| image.name[..end+10].to_owned())
    ).collect();
    for path in paths {
        if env.fs.read(crate::fs::GuestPath::new(&format!("{path}/Info.plist"))).is_err() { continue; }
        let path = from_rust_string(env, path);
        let bundle: id = msg_class![env;NSBundle bundleWithPath:path];
        release(env, path);
        let found: id = msg![env;bundle bundleIdentifier];
        if found != nil && ns_string::to_rust_string(env, found) == target_str { return bundle; }
    }
    log!("Warning: [NSBundle bundleWithIdentifier:{}] not found", target_str);''')
    replace_once(path, '    localization_tables: HashMap<id, id>, // NSString* → NSDictionary*',
                 '    localization_tables: HashMap<(String, String), id>, // (bundle path, table name) → NSDictionary*')
    replace_once(path, '''    // 5. Localization Table Lookup & Caching
''', '''    let bundle_path = host.bundle_path;
    let cache_key = (
        ns_string::to_rust_string(env, bundle_path).into_owned(),
        ns_string::to_rust_string(env, name).into_owned(),
    );
    // 5. Localization Table Lookup & Caching
''')
    replace_once(path, '        .get(&name)\n', '        .get(&cache_key)\n')
    replace_once(path, '        retain(env, name);\n        retain(env, dict);', '        retain(env, dict);')
    replace_once(path, '            .insert(name, dict);', '            .insert(cache_key, dict);')
    path = destination / 'src/frameworks/uikit.rs'
    replace_once(path, 'pub mod ui_font;', 'pub mod ui_font;\nmod oldnewios_pixel_geometry;')
    replace_once(path, '    function_exports: &[', '    function_exports: &[\n        oldnewios_pixel_geometry::FUNCTIONS,')
    path = destination / 'src/frameworks/uikit/ui_view.rs'
    replace_once(path, '- (id)superview {', '''- (CGFloat)_currentScreenScale {
    let window: id = msg![env;this window];
    let screen: id = if window != nil { msg![env;window screen] } else { msg_class![env;UIScreen mainScreen] };
    msg![env;screen scale]
}
- (id)superview {''')
