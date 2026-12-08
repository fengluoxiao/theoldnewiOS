//! Exercise the actual production VFS against host-side disappearance on iOS27.
use crate::{Environment,fs::{FsError,GuestPath}};
pub fn run(env:&mut Environment) {
    let dir=env.fs.home_directory().join("Library/Caches/oldnewios-ci-file-errors");
    env.fs.create_dir_all(&dir).unwrap();
    let path=dir.join("cache.tmp");
    env.fs.write(&path,b"first").unwrap();
    crate::fs::ci_remove_backing_file(&env.fs,GuestPath::new(path.as_str()));
    assert!(env.fs.open(&path).is_err());
    assert!(matches!(env.fs.remove(&path),Err(FsError::DoesNotExist)));
    assert!(!env.fs.exists(GuestPath::new(path.as_str())));
    env.fs.write(&path,b"replacement").unwrap();
    crate::fs::ci_remove_backing_file(&env.fs,GuestPath::new(path.as_str()));
    // O_CREAT recreates an existing indexed file whose host backing vanished.
    env.fs.write(&path,b"recreated").unwrap();
    assert_eq!(env.fs.read(&path).unwrap(),b"recreated");
    assert!(matches!(env.fs.remove(&dir),Err(FsError::DirectoryNotEmpty)));
    env.fs.remove(&path).unwrap();env.fs.remove(&dir).unwrap();
    eprintln!("[CI-FS-TEST] missing-cache errors, stale-entry removal, O_CREAT recovery and directory preservation passed");
}
