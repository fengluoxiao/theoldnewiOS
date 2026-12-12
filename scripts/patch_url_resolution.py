"""Use the host Foundation URL resolver for absolute and relative URI paths."""


def apply(root, replace_once):
    replace_once(root/'src/frameworks/foundation.rs','pub mod ns_url;',
                 'pub mod ns_url;\npub(crate) mod oldnewios_url;')
    path=root/'src/frameworks/foundation/ns_url.rs'
    source=path.read_text(encoding='utf-8')
    replace_once(path,'isDirectory:(bool)_is_dir {','isDirectory:(bool)is_dir {')
    replace_once(path,'''    let copied_path: id = msg![env; expanded_path copy];''','''    let mut expanded=to_rust_string(env,expanded_path).into_owned();
    if is_dir && !expanded.ends_with('/') {expanded.push('/');}
    let copied_path=from_rust_string(env,expanded);''')
    source=path.read_text(encoding='utf-8')
    start=source.index('    if url_str.starts_with("file:") {',source.index('- (id)initWithString:(id)url {'))
    end=source.index('\n    let url: id = msg![env; url copy];',start)
    source=source[:start]+'''    if url_str.starts_with("file:") {
        let directory=url_str.ends_with('/');
        let decoded=super::oldnewios_url::decode_file(env,url);
        if decoded==nil {release(env,this);return nil;}
        return msg![env;this initFileURLWithPath:decoded isDirectory:directory];
    }
''' + source[end:]
    signatures=[
        ('- (id)initWithString:(id)url // NSString*\n       relativeToURL:(id)base_url { // NSURL*','''
    let resolved: id = msg_class![env;NSURL URLWithString:url relativeToURL:base_url];
    if resolved == nil {release(env,this);return nil;}
    let absolute: id = msg![env;resolved absoluteString];
    msg![env;this initWithString:absolute]
'''),
        ('- (id)absoluteString {','''
    let (text,working)=match env.objc.borrow::<NSURLHostObject>(this) {
        NSURLHostObject::FileURL{ns_string,working_directory}=>(*ns_string,Some(working_directory.as_str().to_owned())),
        NSURLHostObject::OtherURL{ns_string}=>(*ns_string,None),
    };
    if let Some(working)=working {super::oldnewios_url::file_absolute(env,text,&working)}else{text}
'''),
        ('- (id)path {','\n    super::oldnewios_url::path(env,this)\n'),
        ('+ (id)URLWithString:(id)url // NSString*\n      relativeToURL:(id)base_url { // NSURL*','\n    super::oldnewios_url::transform(env,0,url,base_url,false)\n'),
        ('- (id)URLByDeletingLastPathComponent {','\n    super::oldnewios_url::transform(env,1,nil,this,false)\n'),
        ('- (id)URLByAppendingPathComponent:(id)path_component // NSString*\n                      isDirectory:(bool)is_directory {','\n    super::oldnewios_url::transform(env,2,path_component,this,is_directory)\n')]
    for signature,body in signatures:
        assert source.count(signature)==1,signature
        a=source.index(signature);b=source.index('\n}',a)+2
        source=source[:a]+signature+body+'}'+source[b:]
    path.write_text(source,encoding='utf-8',newline='\n')
