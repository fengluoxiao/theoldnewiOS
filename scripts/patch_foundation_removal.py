"""Implement NSFileManager's recursive item-removal contract in the guest VFS."""


def apply(root, replace_once):
    path=root/'src/frameworks/foundation/ns_file_manager.rs'
    replace_once(path,'    match env.fs.remove(GuestPath::new(&path_str)) {','    match oldnewios_remove::remove(env,GuestPath::new(&path_str)) {')
    # Clear stale NSError output on successful calls as Foundation does.
    replace_once(path,'''- (bool)removeItemAtPath:(id)path
                   error:(MutPtr<id>)out_error {''','''- (bool)removeItemAtPath:(id)path
                   error:(MutPtr<id>)out_error {
    if !out_error.is_null(){env.mem.write(out_error,nil);}''')
    with path.open('a',encoding='utf-8',newline='\n') as stream:
        stream.write('\nmod oldnewios_remove;\n')
