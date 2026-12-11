"""Bridge catalog data and locale-sensitive text to modern Apple frameworks."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_image.rs'
    replace_once(path, 'mod oldnewios_images;', 'mod oldnewios_images;\nmod oldnewios_catalog;')
    replace_once(path, '    failed_load_reports: u32,',
                 '    failed_load_reports: u32,\n    catalogs: HashMap<String, Option<oldnewios_catalog::Catalog>>,')
    path = root / 'src/frameworks/foundation/ns_string.rs'
    with path.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\nmod oldnewios_casing;\n')
    replace_once(path, '- (id)lowercaseString {', '''- (id)uppercaseStringWithLocale:(id)locale { oldnewios_casing::transform(env,this,locale,0) }
- (id)lowercaseStringWithLocale:(id)locale { oldnewios_casing::transform(env,this,locale,1) }
- (id)capitalizedStringWithLocale:(id)locale { oldnewios_casing::transform(env,this,locale,2) }
- (id)localizedUppercaseString { let locale:id=msg_class![env;NSLocale currentLocale];oldnewios_casing::transform(env,this,locale,0) }
- (id)localizedLowercaseString { let locale:id=msg_class![env;NSLocale currentLocale];oldnewios_casing::transform(env,this,locale,1) }
- (id)localizedCapitalizedString { let locale:id=msg_class![env;NSLocale currentLocale];oldnewios_casing::transform(env,this,locale,2) }

- (id)lowercaseString {''')
    path = root / 'src/fs.rs'
    replace_once(path, '                Ok(()) => log!("[RESOURCE-PACK] mounted read-only Library/System resources"),', '''                Ok(()) => {
                    if let Err(error)=resource_pack::mount_application(&mut root,Path::new(&source),bundle_id,bundle_guest_path.as_str()){
                        log!("[RESOURCE-PACK] application resources not mounted: {}",error);
                    }
                    log!("[RESOURCE-PACK] mounted read-only resources");
                },''')
