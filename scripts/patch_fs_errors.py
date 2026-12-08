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
    path.write_text(source,encoding='utf-8',newline='\n')
