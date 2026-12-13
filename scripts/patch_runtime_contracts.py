"""Preserve original ivar metadata and expose the complete reflection batch."""
def apply(root,replace_once):
    p=root/'src/objc.rs'
    replace_once(p,'mod host_imps;','mod host_imps;\npub(crate) mod oldnewios_runtime_contracts;')
    replace_once(p,'pub struct ObjC {','pub struct ObjC {\n    runtime_contracts: oldnewios_runtime_contracts::State,')
    replace_once(p,'            imp_tokens: HashMap::new(),','            imp_tokens: HashMap::new(),\n            runtime_contracts: Default::default(),')
    replace_once(p,'function_exports: &[FUNCTIONS, weak::FUNCTIONS],',
        'function_exports: &[FUNCTIONS, weak::FUNCTIONS, oldnewios_runtime_contracts::FUNCTIONS],')
    p=root/'src/objc/classes.rs'
    replace_once(p,'    pub(super) ivars: HashMap<String, (ConstPtr<GuestUSize>, u32)>,',
        '    pub(super) ivars: HashMap<String, (ConstPtr<GuestUSize>, u32)>,\n'
        '    pub(super) ivar_metadata: HashMap<String, ConstVoidPtr>,\n'
        '    pub(super) ivar_ownership: (ConstPtr<u8>, ConstPtr<u8>),\n'
        '    pub(super) ivar_arc: bool,')
    s=p.read_text(encoding='utf-8')
    import re
    s,n=re.subn(r'(?m)^(\s*)ivars: (HashMap::default\(\)|HashMap::new\(\)|Default::default\(\)),',
        lambda m:m[0]+'\n'+m[1]+'ivar_metadata: HashMap::new(),\n'+m[1]+
            'ivar_ownership: (Ptr::null(), Ptr::null()),\n'+m[1]+'ivar_arc: false,',s)
    assert n==3,('ivar metadata constructors',n)
    before='''            _base_protocols,
            ivars,
            _base_properties,'''
    assert s.count(before)==1
    s=s.replace(before,before+'\n            _flags, _reserved, _weak_ivar_layout,')
    start=s.index('        let mut host_object = ClassHostObject {')
    end=s.index('        if !base_methods.is_null()',start)
    body=s[start:end].replace('ivar_ownership: (Ptr::null(), Ptr::null()),',
        'ivar_ownership: (Ptr::from_bits(_reserved), Ptr::from_bits(_weak_ivar_layout)),')
    body=body.replace('ivar_arc: false,','ivar_arc: _flags & 128 != 0,')
    s=s[:start]+body+s[end:]
    start=s.index('pub fn class_copyIvarList(')
    end=s.index('\n}\n',start)+2
    s=s[:start]+'''pub fn class_copyIvarList(env:&mut crate::Environment,cls:Class,out_count:crate::mem::MutPtr<u32>)
    -> crate::mem::MutPtr<ConstVoidPtr> {
    super::oldnewios_runtime_contracts::class_copyIvarList(env,cls,out_count)
}'''+s[end:]
    start=s.index('pub fn method_getTypeEncoding(')
    end=s.index('\n}\n',start)+2
    s=s[:start]+'''pub fn method_getTypeEncoding(env:&mut crate::Environment,m:ConstVoidPtr)->ConstVoidPtr {
    let Some((class,selector))=method_handle_decode(env,m)else{return Ptr::null();};
    let Some(types)=super::oldnewios_signature::lookup(env,class,selector)else{return Ptr::null();};
    super::oldnewios_runtime_contracts::intern_type(env,&types)
}'''+s[end:]
    p.write_text(s,encoding='utf-8',newline='\n')
    p=root/'src/objc/properties.rs'
    replace_once(p,'            self.ivars.insert(name_string.into(), (offset, alignment));',
        '            self.ivar_metadata.insert(name_string.into(),ivar_ptr.cast());\n'
        '            self.ivars.insert(name_string.into(), (offset, alignment));')
