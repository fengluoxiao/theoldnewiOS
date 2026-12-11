"""Register Objective-C definitions across images before reconciling inheritance."""


def apply(root, replace_once):
    path = root / 'src/objc/classes.rs'
    replace_once(path, 'impl ObjC {', 'mod image_registration;\n\nimpl ObjC {')
    replace_once(path,
        '    pub fn register_bin_classes(&mut self, bundle: &bundle::Bundle, bin: &MachO, mem: &mut Mem) {',
        '    fn register_image_class_definitions(&mut self, bundle: &bundle::Bundle, bin: &MachO, mem: &mut Mem) {')
    replace_once(path, '        let mut queue = VecDeque::<Class>::new();', '''    }

    fn reconcile_image_classes(&mut self, mem: &mut Mem) {
        let mut queue = VecDeque::<Class>::new();''')
    replace_once(path, '                            max_alignment = max_alignment.max(*align);', '''                            // ObjC ivar metadata stores log2(alignment),
                            // with UINT32_MAX denoting the pointer alignment.
                            let alignment = if *align == u32::MAX { 4 } else {
                                1u32.checked_shl(*align).expect("invalid ivar alignment")
                            };
                            max_alignment = max_alignment.max(alignment);''')
    replace_once(path, '                            *offset = Ptr::from_bits((*offset).to_bits() + diff);', '''                            // The ivar owns an offset *cell*. Compiled accessors
                            // read its contents; moving the cell's address loses
                            // both guest access and runtime introspection.
                            let updated = mem.read(*offset).checked_add(diff)
                                .expect("ivar offset overflow");
                            mem.write(offset.cast_mut(), updated);''')
    path = root / 'src/dyld.rs'
    replace_once(path, '        objc.register_bin_selectors(&bins[0], mem);', '''        for bin in bins {
            objc.register_bin_selectors(bin, mem);
            objc.predeclare_bin_classes(bin, mem);
        }''')
    replace_once(path, '        objc.register_bin_classes(bundle, &bins[0], mem);',
        '        objc.register_bins_classes(bundle, bins, mem);')
    replace_once(path, '        objc.register_bin_categories(&bins[0], mem);', '''        for bin in bins {
            objc.register_bin_categories(bin, mem);
        }''')
    replace_once(path, '        ns_string::register_constant_strings(&bins[0], mem, objc);', '''        for bin in bins {
            ns_string::register_constant_strings(bin, mem, objc);
        }''')
    replace_once(root / 'src/objc/methods.rs',
        '        let method_list_t { entsize, count } = mem.read(method_list_ptr);', '''        let method_list_t { entsize, count } = mem.read(method_list_ptr);
        // objc4 marks preoptimized absolute method lists in the two low
        // bits. Those flags are not part of the entry stride (12 | 3 = 15).
        let entsize = entsize & !3;''')
    replace_once(root / 'src/mach_o.rs', 'const VM_PROT_READ: vm_prot_t = 1;',
        'pub(crate) mod shared_cache;\npub(crate) mod cached_images;\n\nconst VM_PROT_READ: vm_prot_t = 1;')
    replace_once(root / 'src/mem.rs', 'mod allocator;', 'mod allocator;\nmod cache_file;')
    replace_once(root / 'src/environment.rs', '        let mut dylibs = Vec::new();',
        '''        let cached_images = crate::mach_o::cached_images::load(&executable.dynamic_libraries, &mut mem)?;
        let mut dylibs = cached_images.images;''')
    replace_once(root / 'src/environment.rs', '        let mut seen_dylibs = HashSet::new();', '''        pending_dylibs.extend(dylibs.iter().flat_map(|image|image.dynamic_libraries.iter().cloned()));
        let mut seen_dylibs: HashSet<String> = dylibs.iter().map(|image|image.name.clone()).collect();''')
    replace_once(root / 'src/environment.rs',
        '        dyld.do_initial_linking(&bundle, &bins, &mut mem, &mut objc);',
        '''        dyld.do_initial_linking(&bundle, &bins, &mut mem, &mut objc);
        // Shared constant strings are metadata for linked images, not extra
        // executable images with null Mach-O headers in the dyld catalogue.
        for image in &cached_images.constant_strings {
            crate::frameworks::foundation::ns_string::register_constant_strings(image, &mut mem, &mut objc);
        }''')
    replace_once(root / 'src/frameworks/foundation/ns_bundle.rs', '''+ (id)bundleForClass:(id)_aClass {
    // Return the main bundle. For single-bundle iPhone apps this is always
    // correct.
    // A full implementation would look up which bundle contains the given
    // class.
    msg_class![env; NSBundle mainBundle]
}''', '''+ (id)bundleForClass:(id)a_class {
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
}''')
