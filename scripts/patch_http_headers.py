"""HTTP field names are case insensitive; replacements must preserve ownership."""


def apply(root, replace_once):
    path=root/'src/frameworks/foundation/ns_url_request.rs'
    replace_once(path,'pub const CLASSES: ClassExports = objc_classes! {','''fn header_value(env:&mut crate::Environment,fields:id,field:id)->id {
    if field==nil {return nil;}
    let wanted=to_rust_string(env,field).into_owned();let keys:id=msg![env;fields allKeys];let count:u32=msg![env;keys count];
    for i in 0..count {
        let key:id=msg![env;keys objectAtIndex:i];
        if to_rust_string(env,key).eq_ignore_ascii_case(&wanted) {return msg![env;fields objectForKey:key];}
    }
    nil
}
fn set_header_value(env:&mut crate::Environment,fields:id,field:id,value:id) {
    if field==nil {return;}
    retain(env,value);
    let wanted=to_rust_string(env,field).into_owned();let keys:id=msg![env;fields allKeys];let count:u32=msg![env;keys count];
    for i in 0..count {
        let key:id=msg![env;keys objectAtIndex:i];
        if to_rust_string(env,key).eq_ignore_ascii_case(&wanted) {()=msg![env;fields removeObjectForKey:key];}
    }
    if value!=nil {()=msg![env;fields setObject:value forKey:field];}
    release(env,value);
}
pub const CLASSES: ClassExports = objc_classes! {''')
    replacements=[
        ('- (id)valueForHTTPHeaderField:(id)field {', '''
    let fields=env.objc.borrow::<NSURLRequestHostObject>(this).http_header_fields;
    header_value(env,fields,field)
'''),
        ('- (())setValue:(id)value forHTTPHeaderField:(id)field {','''
    let fields=env.objc.borrow::<NSURLRequestHostObject>(this).http_header_fields;
    set_header_value(env,fields,field,value);
'''),
        ('- (())addValue:(id)value forHTTPHeaderField:(id)field {','''
    if field==nil || value==nil {return;}
    let fields=env.objc.borrow::<NSURLRequestHostObject>(this).http_header_fields;
    let existing=header_value(env,fields,field);
    if existing==nil {set_header_value(env,fields,field,value);} else {
        let a=to_rust_string(env,existing).into_owned();let b=to_rust_string(env,value).into_owned();
        let combined=ns_string::from_rust_string(env,format!("{a}, {b}"));
        set_header_value(env,fields,field,combined);release(env,combined);
    }
'''),
        ('- (())setAllHTTPHeaderFields:(id)header_fields {','''
    let copy:id=if header_fields==nil {msg_class![env;NSMutableDictionary new]}else{msg![env;header_fields mutableCopy]};
    let old=std::mem::replace(&mut env.objc.borrow_mut::<NSURLRequestHostObject>(this).http_header_fields,copy);release(env,old);
''')]
    for signature,body in replacements:
        source=path.read_text(encoding='utf-8');a=source.index(signature);b=source.index('\n}',a)+2
        source=source[:a]+signature+body+'}'+source[b:]
        path.write_text(source,encoding='utf-8',newline='\n')
