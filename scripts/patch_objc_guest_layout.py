"""Keep verified lower-framework ivars in actual ARM32 guest memory."""


def apply(root,replace_once):
    replace_once(root/'src/environment.rs','        self.current_thread = new_thread;',
        '        self.current_thread = new_thread;\n'
        '        crate::frameworks::core_text::native_fonts::glyph_storage::thread_switched(new_thread);')
    path=root/'src/objc.rs'
    replace_once(path,'mod objects;','mod objects;\npub(crate) mod oldnewios_layout;')
    path=root/'src/objc/classes.rs'
    replace_once(path,'    pub superclass: Option<&\'static str>,',
        '    pub superclass: Option<&\'static str>,\n    pub guest_layout: Option<&\'static super::oldnewios_layout::GuestLayout>,')
    replace_once(path,'            @implementation $class_name:ident $(: $superclass_name:ident)?',
        '            @implementation $class_name:ident $(: $superclass_name:ident)?\n            $(@guest_layout $layout:path;)?')
    replace_once(path,'                    name: _OBJC_CURRENT_CLASS,',
        '                    name: _OBJC_CURRENT_CLASS,\n                    guest_layout: $crate::_objc_guest_layout!($($layout)?),')
    replace_once(path,'        objc: &ObjC,\n    ) -> Self {',
        '        objc: &ObjC,\n        mem: &mut Mem,\n    ) -> Self {')
    replace_once(path,'        let size = guest_size_of::<objc_object>();\n        ClassHostObject {',
        '        let size = if !is_metaclass && superclass != nil { objc.class_instance_size(superclass) }\n'
        '            else { guest_size_of::<objc_object>() };\n        let mut object=ClassHostObject {')
    replace_once(path,'            properties: HashMap::default(),\n        }\n    }\n\n    fn from_bin(',
        '            properties: HashMap::default(),\n        };\n'
        '        if !is_metaclass { if let Some(layout)=template.guest_layout {\n'
        '            super::oldnewios_layout::install(&mut object,layout,mem);\n'
        '        }}\n        object\n    }\n\n    fn from_bin(')
    source=path.read_text(encoding='utf-8')
    source=source.replace('''        // For our host implementations we store all data in host objects, so
        // there are no ivars and the size is always just the isa pointer.
        // This is true for both classes and normal objects.''','''        // Host bookkeeping may coexist with compiled superclass fields.
        // Preserve inherited storage and any verified guest layout contract.''')
    before='                self,\n            ));'
    assert source.count(before)==2
    source=source.replace(before,'                self,\n                mem,\n            ));')
    source+='''
#[doc(hidden)]
#[macro_export]
macro_rules! _objc_guest_layout {
    ($layout:path)=>{Some(&$layout)};
    ()=>{None};
}
'''
    path.write_text(source,encoding='utf-8',newline='\n')
