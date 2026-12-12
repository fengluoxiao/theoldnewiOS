//! Exercise the actual production VFS against host-side disappearance on iOS27.
use crate::objc::{id, msg, msg_class, nil, release};
use crate::{
    fs::{FsError, GuestPath},
    Environment,
};
pub fn run(env: &mut Environment) {
    let dir = env
        .fs
        .home_directory()
        .join("Library/Caches/oldnewios-ci-file-errors");
    env.fs.create_dir_all(&dir).unwrap();
    let path = dir.join("cache.tmp");
    env.fs.write(&path, b"first").unwrap();
    crate::fs::ci_remove_backing_file(&env.fs, GuestPath::new(path.as_str()));
    assert!(env.fs.open(&path).is_err());
    assert!(matches!(env.fs.remove(&path), Err(FsError::DoesNotExist)));
    assert!(!env.fs.exists(GuestPath::new(path.as_str())));
    env.fs.write(&path, b"replacement").unwrap();
    crate::fs::ci_remove_backing_file(&env.fs, GuestPath::new(path.as_str()));
    // O_CREAT recreates an existing indexed file whose host backing vanished.
    env.fs.write(&path, b"recreated").unwrap();
    assert_eq!(env.fs.read(&path).unwrap(), b"recreated");
    assert!(matches!(
        env.fs.remove(&dir),
        Err(FsError::DirectoryNotEmpty)
    ));
    env.fs.remove(&path).unwrap();
    env.fs.remove(&dir).unwrap();
    eprintln!("[CI-FS-TEST] missing-cache errors, stale-entry removal, O_CREAT recovery and directory preservation passed");

    let pool: id = msg_class![env;NSAutoreleasePool new];
    let parent = env
        .fs
        .home_directory()
        .join("Library/Caches/oldnewios-ci-directory-errors");
    let child = parent.join("leaf");
    env.fs.create_dir_all(&parent).unwrap();
    crate::fs::ci_remove_backing_directory(&env.fs, GuestPath::new(parent.as_str()));
    assert!(matches!(
        env.fs.create_dir(&child),
        Err(FsError::NonexistentParentDir)
    ));
    let manager: id = msg_class![env;NSFileManager defaultManager];
    let name =
        crate::frameworks::foundation::ns_string::from_rust_string(env, child.as_str().to_owned());
    let error = env.mem.alloc(4).cast::<id>();
    env.mem.write(error, nil);
    let created: bool = msg![env;manager createDirectoryAtPath:name withIntermediateDirectories:false attributes:nil error:error];
    assert!(!created);
    let object: id = env.mem.read(error);
    assert!(object != nil);
    let code: i32 = msg![env;object code];
    assert_eq!(code, 4);
    env.mem.write(error, nil);
    let created: bool = msg![env;manager createDirectoryAtPath:name withIntermediateDirectories:true attributes:nil error:error];
    assert!(created);
    assert!(env.mem.read(error) == nil);
    let contents = child.join("keep");
    env.fs.write(&contents, b"original").unwrap();
    assert!(matches!(
        env.fs.create_dir_all(&contents),
        Err(FsError::AlreadyExist)
    ));
    assert!(matches!(
        env.fs.create_dir_all(contents.join("bad")),
        Err(FsError::InvalidParentDir)
    ));
    assert_eq!(env.fs.read(&contents).unwrap(), b"original");
    env.fs.remove(&contents).unwrap();
    env.fs.remove(&child).unwrap();
    // Existing virtual directory is not sufficient when its backing vanished.
    crate::fs::ci_remove_backing_directory(&env.fs, GuestPath::new(parent.as_str()));
    env.fs.create_dir_all(&parent).unwrap();
    let contents = parent.join("restored");
    env.fs.write(&contents, b"restored").unwrap();
    env.fs.remove(&contents).unwrap();
    env.fs.remove(&parent).unwrap();
    env.mem.free(error.cast());
    release(env, name);
    let root = env
        .fs
        .home_directory()
        .join("Library/Caches/ci-recursive-removal");
    let sibling = env
        .fs
        .home_directory()
        .join("Library/Caches/ci-removal-neighbour");
    env.fs.create_dir_all(root.join("nested/deeper")).unwrap();
    env.fs
        .write(root.join("nested/deeper/file"), b"remove")
        .unwrap();
    env.fs.write(&sibling, b"preserve").unwrap();
    let name =
        crate::frameworks::foundation::ns_string::from_rust_string(env, root.as_str().to_owned());
    let failure = env.mem.alloc_and_write(nil);
    let removed: bool = msg![env;manager removeItemAtPath:name error:failure];
    assert!(removed);
    assert_eq!(env.mem.read(failure), nil);
    assert!(!env.fs.exists(&root));
    assert_eq!(env.fs.read(&sibling).unwrap(), b"preserve");
    env.fs.remove(&sibling).unwrap();
    env.mem.free(failure.cast());
    release(env, name);
    release(env, pool);
    eprintln!("[CI-FS-DIRECTORY-TEST] native iOS27 stale-directory recovery, nonrecursive failure, Foundation NSError and file-collision preservation passed");
}
