"""Bridge JavaScriptCore through the sandboxed native iOS VM and guest ABI."""


def apply(root, replace_once):
    replace_once(root/'src/frameworks.rs', 'pub mod image_io;', 'pub mod image_io;\npub mod javascript_core;')
    replace_once(root/'src/frameworks.rs', '    foundation: foundation::State,',
                 '    foundation: foundation::State,\n    javascript_core: javascript_core::State,')
    replace_once(root/'src/dyld/dylib_list.rs', '    &frameworks::image_io::DYLIB,',
                 '    &frameworks::image_io::DYLIB,\n    &frameworks::javascript_core::DYLIB,')
    replace_once(root/'src/objc.rs', 'pub(crate) mod oldnewios_signature;',
                 'pub(crate) mod oldnewios_signature;\npub(crate) mod js_export;')
    # Earlier ownership patches may already expose the weak-reference API.
    path=root/'src/objc.rs'
    if '\nmod weak;\n' in path.read_text(encoding='utf-8'):
        replace_once(path,'\nmod weak;\n','\npub(crate) mod weak;\n')
    path = root/'src/objc/classes.rs'
    replace_once(path, '    pub(super) guest_method_signatures: HashMap<SEL, ConstPtr<u8>>,',
                 '    pub(super) guest_method_signatures: HashMap<SEL, ConstPtr<u8>>,\n'
                 '    pub(super) binary_protocols: ConstVoidPtr,')
    replace_once(path, '            guest_method_signatures: HashMap::default(),',
                 '            guest_method_signatures: HashMap::default(),\n            binary_protocols: Ptr::null(),')
    replace_once(path, '            base_methods,\n            ivars,',
                 '            base_methods,\n            _base_protocols,\n            ivars,')
    replace_once(path, '            guest_method_signatures: HashMap::new(),',
                 '            guest_method_signatures: HashMap::new(),\n            binary_protocols: _base_protocols,')
    replace_once(path, '                        guest_method_signatures: Default::default(),',
                 '                        guest_method_signatures: Default::default(),\n                        binary_protocols: Ptr::null(),')
    replace_once(root/'build.rs', '"media_library", "http_session"] {',
                 '"media_library", "http_session", "javascript_core"] {')
