"""Use object ownership and correct ARM32 signatures for ObjC runtime APIs."""
import re
def apply(root,replace_once):
    path=root/'src/objc.rs'
    replace_once(path,'mod classes;','mod classes;\npub mod arc;')
    replace_once(path,'    export_c_func!(objc_autoreleasePoolPush(_)),','    export_c_func!(objc_autoreleasePoolPush()),')
    replace_once(path,'    export_c_func!(objc_getMetaClass(_, _)),','    export_c_func!(objc_getMetaClass(_)),')
    replace_once(path,'    export_c_func!(class_getInstanceSize(_, _)),','    export_c_func!(class_getInstanceSize(_)),')
    replace_once(path,'            method_handles: HashMap::new(),',
                 '            class_name_cache: HashMap::new(),\n            method_handles: HashMap::new(),')
    replace_once(path,'    pub(super) method_handles:',
                 '    pub(super) class_name_cache: HashMap<String,crate::mem::ConstPtr<u8>>,\n    pub(super) method_handles:')
    path=root/'src/objc/classes.rs';source=path.read_text(encoding='utf-8')
    functions={
      'objc_retainAutoreleasedReturnValue':'''pub fn objc_retainAutoreleasedReturnValue(env:&mut crate::Environment,object:id)->id {
    super::arc::retain_return(env,object)
}''',
      'objc_autoreleaseReturnValue':'''pub fn objc_autoreleaseReturnValue(env:&mut crate::Environment,object:id)->id {
    super::arc::autorelease_return(env,object)
}''',
      'objc_retainAutoreleaseReturnValue':'''pub fn objc_retainAutoreleaseReturnValue(env:&mut crate::Environment,object:id)->id {
    super::arc::retain_autorelease_return(env,object)
}''',
      'objc_autoreleasePoolPush':'''pub fn objc_autoreleasePoolPush(env:&mut crate::Environment)->MutVoidPtr {
    super::arc::pool_push(env)
}''',
      'objc_autoreleasePoolPop':'''pub fn objc_autoreleasePoolPop(env:&mut crate::Environment,token:MutVoidPtr) {
    super::arc::pool_pop(env,token);
}''',
      'objc_release':'''pub fn objc_release(env:&mut crate::Environment,object:id) {
    crate::objc::release(env,object);
}''',
      'class_getInstanceSize':'''pub fn class_getInstanceSize(env:&mut crate::Environment,class:Class)->crate::mem::GuestUSize {
    if class.is_null() {0}else{env.objc.class_instance_size(class)}
}''',
      'objc_getMetaClass':'''pub fn objc_getMetaClass(env:&mut crate::Environment,name:ConstPtr<u8>)->Class {
    if name.is_null() {return nil;}
    let Ok(name)=env.mem.cstr_at_utf8(name).map(str::to_owned) else {return nil;};
    if let Some(class)=env.objc.get_class(&name,true,&env.mem) {return class;}
    if ObjC::find_template(&name).is_some() {return env.objc.link_class(&name,true,&mut env.mem);}
    nil
}''',
      'object_getClassName':'''pub fn object_getClassName(env:&mut crate::Environment,object:id)->ConstPtr<u8> {
    let class=ObjC::read_isa(object,&env.mem);class_getName(env,class)
}''',
      'class_getName':'''pub fn class_getName(env:&mut crate::Environment,class:Class)->ConstPtr<u8> {
    let name=if class.is_null() {"nil".to_owned()}else{env.objc.get_class_name(class).to_owned()};
    if let Some(&existing)=env.objc.class_name_cache.get(&name) {return existing;}
    let len:u32=name.len().try_into().expect("Class name too long");
    let buffer=env.mem.alloc(len+1).cast::<u8>();
    env.mem.bytes_at_mut(buffer,len).copy_from_slice(name.as_bytes());env.mem.write(buffer+len,0u8);
    let buffer=buffer.cast_const();env.objc.class_name_cache.insert(name,buffer);buffer
}''',
    }
    for name,body in functions.items():
        pattern=r'pub fn '+re.escape(name)+r'\b.*?\n}'
        source,count=re.subn(pattern,lambda _:body,source,flags=re.S)
        if count!=1:raise RuntimeError(f'Expected one {name} implementation; found {count}')
    path.write_text(source,encoding='utf-8',newline='\n')
