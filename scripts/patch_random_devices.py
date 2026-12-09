"""Expose only Apple's two entropy devices through the guest filesystem.

Use real kernel descriptors: read/close/dup and error behavior remain native.
Never mount the host's general /dev directory into the guest namespace.
"""


def apply(root, replace_once):
    path = root / 'src/fs.rs'
    before = '        log_dbg!("Initial filesystem layout: {:#?}", root);'
    after = '''        // Named entropy streams are part of the Darwin userspace ABI.
        // Mono/IL2CPP and other libraries open them through POSIX stdio.
        #[cfg(target_vendor = "apple")]
        let root = root.with_child("dev", FsNode::dir()
            .with_child("random", FsNode::File {
                location: FileLocation::Path(PathBuf::from("/dev/random")),
                writeable: true,
            })
            .with_child("urandom", FsNode::File {
                location: FileLocation::Path(PathBuf::from("/dev/urandom")),
                writeable: true,
            }));
'''
    replace_once(path, before, after + before)
    path = root / 'src/libc/posix_io/stat.rs'
    before = '    // FIXME: This implementation is highly incomplete. fstat() returns a huge'
    after = '''    // A kernel entropy descriptor is a character device, not a regular
    // file. In particular managed FileStream must not assume it has a length.
    #[cfg(target_vendor = "apple")]
    if let GuestFile::File(ref native) = file.file {
        use std::os::unix::fs::FileTypeExt;
        if native.metadata().is_ok_and(|metadata| metadata.file_type().is_char_device()) {
            let mut result = stat::default();
            result.st_mode = S_IFCHR | 0o666;
            result.st_nlink = 1;
            env.mem.write(buf, result);
            return 0;
        }
    }

'''
    replace_once(path, before, after + before)
    # stat(path) must report the same device kind as fstat(open(path)).
    before = '    let guest_path = GuestPath::new(&resolved_path);'
    after = '''    #[cfg(target_vendor = "apple")]
    if matches!(path_str.as_str(), "/dev/random" | "/dev/urandom") {
        let mut result = stat::default();
        result.st_mode = S_IFCHR | 0o666;
        result.st_nlink = 1;
        env.mem.write(buf, result);
        return 0;
    }

'''
    # Limit the insertion to stat(), not unrelated helpers using GuestPath.
    source = path.read_text(encoding='utf-8')
    start = source.index('fn stat(env:')
    prefix, body = source[:start], source[start:]
    if before not in body:
        raise RuntimeError('stat path layout changed')
    body = body.replace(before, after + before, 1)
    path.write_text(prefix + body, encoding='utf-8', newline='\n')
