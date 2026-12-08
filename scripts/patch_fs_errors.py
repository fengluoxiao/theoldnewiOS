"""Return filesystem failures to callers instead of aborting the iOS host."""
def apply(destination, replace_once):
    path=destination/'src/fs.rs'
    replace_once(path,'mod bundle;','mod bundle;\nmod oldnewios_io;')
    source=path.read_text(encoding='utf-8')
    start=source.index('    pub fn remove<P: AsRef<GuestPath>>')
    end=source.index('    /// Like [std::fs::create_dir_all]',start)
    source=source[:start]+'''    pub fn remove<P: AsRef<GuestPath>>(&mut self, path: P) -> Result<(), FsError> {
        let path=path.as_ref();
        let (parent,name)=self.lookup_parent_node(path).ok_or(FsError::NonexistentParentDir)?;
        let FsNode::Directory {children,writeable}=parent else {return Err(FsError::InvalidParentDir)};
        if writeable.is_none() {return Err(FsError::ReadonlyParentDir)}
        let node=children.get(&name).ok_or(FsError::DoesNotExist)?;
        let result=match node {
            FsNode::File {location,writeable} => {
                if !writeable {return Err(FsError::AccessDenied)}
                let FileLocation::Path(host_path)=location else {return Err(FsError::AccessDenied)};
                std::fs::remove_file(host_path)
            }
            FsNode::Directory {children,writeable} => {
                if !children.is_empty() {return Err(FsError::DirectoryNotEmpty)}
                let Some(host_path)=writeable else {return Err(FsError::AccessDenied)};
                std::fs::remove_dir(host_path)
            }
        };
        oldnewios_io::finish_remove(children,&name,result)
    }

'''+source[end:]
    # File-not-found, permission and I/O errors are legal API outcomes. O_CREAT
    # must also work when a previously indexed backing file has disappeared.
    source=source.replace('let host_file = handle_open_err(File::open(host_path), host_path);',
                          'let host_file = File::open(host_path).map_err(|_| ())?;')
    before='''                            let file = handle_open_err(
                                File::options()
                                    .read(read)
                                    .write(write)
                                    .append(append)
                                    .create(false)
                                    .truncate(truncate)
                                    .open(host_path),
                                host_path,
                            );'''
    assert source.count(before)==1
    source=source.replace(before,'''                            let file = File::options()
                                .read(read).write(write).append(append)
                                .create(create).truncate(truncate)
                                .open(host_path).map_err(|_| ())?;''')
    before='''        let file = handle_open_err(
            File::options()
                .read(read)
                .write(write)
                .append(append)
                .create(create)
                .truncate(truncate)
                .open(&host_path),
            &host_path,
        );'''
    assert source.count(before)==1
    source=source.replace(before,'''        let file = File::options()
            .read(read).write(write).append(append).create(create).truncate(truncate)
            .open(&host_path).map_err(|_| ())?;''')
    start=source.index('    pub fn create_dir_all<P: AsRef<GuestPath>>')
    end=source.index('    /// Like [std::fs::create_dir] but for the guest filesystem.',start)
    source=source[:start]+'''    pub fn create_dir_all<P: AsRef<GuestPath>>(&mut self, path: P) -> Result<(), FsError> {
        let components:Vec<String>=resolve_path(path.as_ref(),Some(&self.working_directory))
            .into_iter().map(str::to_owned).collect();
        let mut current=String::new();
        for (index,component) in components.iter().enumerate() {
            current.push('/');current.push_str(component);
            let path=GuestPath::new(&current);
            match self.lookup_node(path) {
                Some(FsNode::Directory {writeable:Some(host),..})=>{
                    // Writable caches can disappear independently of their
                    // indexed VFS nodes. An explicit recursive-create request
                    // must ensure real backing directories, not return early.
                    oldnewios_io::create_directory(host,true)?;
                }
                Some(FsNode::Directory {writeable:None,..})=>{},
                Some(FsNode::File {..})=>return Err(if index+1==components.len()
                    {FsError::AlreadyExist}else{FsError::InvalidParentDir}),
                None=>self.create_dir(path)?,
            }
        }
        Ok(())
    }

'''+source[end:]
    start=source.index('        // Use create_dir but tolerate AlreadyExists')
    # Replace the full host mkdir match up to its following diagnostic.
    end=source.index('        log_dbg!(\n            "Created directory',start)
    source=source[:start]+'''        oldnewios_io::create_directory(&host_path,false)?;
'''+source[end:]
    path.write_text(source,encoding='utf-8',newline='\n')

    stat=destination/'src/libc/posix_io/stat.rs'
    source=stat.read_text(encoding='utf-8')
    start=source.index('fn mkdir(');end=source.index('\n}',start)+2
    block=source[start:end]
    assert block.count('                FsError::ReadonlyParentDir => {')==1
    block=block.replace('                FsError::ReadonlyParentDir => {',
                        '                FsError::ReadonlyParentDir | FsError::AccessDenied => {')
    assert block.count('                _ => {')==1
    block=block.replace('                _ => {','''                FsError::InvalidParentDir => {
                    set_errno(env,crate::libc::errno::ENOTDIR);
                }
                _ => {''')
    stat.write_text(source[:start]+block+source[end:],encoding='utf-8',newline='\n')

    path=destination/'src/frameworks/foundation/ns_file_manager.rs'
    source=path.read_text(encoding='utf-8')
    start=source.index('- (bool)createDirectoryAtPath:(id)path\n  withIntermediateDirectories:')
    end=source.index('- (bool)createSymbolicLinkAtPath:',start)
    source=source[:start]+'''- (bool)createDirectoryAtPath:(id)path
  withIntermediateDirectories:(bool)with_intermediates
                 attributes:(id)_attributes
                        error:(MutPtr<id>)error {
    let result=if path==nil {Err(FsError::DoesNotExist)}else{
        let name=ns_string::to_rust_string(env,path);
        if with_intermediates {env.fs.create_dir_all(GuestPath::new(&name))}
        else {env.fs.create_dir(GuestPath::new(&name))}
    };
    match result {
        Ok(())=>true,
        Err(failure)=>{
            if !error.is_null() {
                let code:i32=match failure {
                    FsError::AlreadyExist=>516,
                    FsError::AccessDenied|FsError::ReadonlyParentDir=>513,
                    FsError::DoesNotExist|FsError::NonexistentParentDir=>4,
                    _=>512,
                };
                let domain=get_static_str(env,NSCocoaErrorDomain);
                let object:id=msg_class![env;NSError alloc];
                let object:id=msg![env;object initWithDomain:domain code:code userInfo:nil];
                let object=autorelease(env,object);env.mem.write(error,object);
            }
            false
        }
    }
}

'''+source[end:]
    path.write_text(source,encoding='utf-8',newline='\n')
