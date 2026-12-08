#![allow(dead_code)]
#[derive(Debug,PartialEq)]
enum FsError {DoesNotExist,DirectoryNotEmpty,InvalidParentDir,AlreadyExist,AccessDenied}
#[path = "../../../runtime/src/fs/oldnewios_io.rs"]
mod oldnewios_io;
#[test]
fn external_removal_returns_enoent_and_removes_stale_directory_entry() {
    let path=std::env::temp_dir().join(format!("oldnewios-fs-error-{}",std::process::id()));
    std::fs::write(&path,b"cache").unwrap();
    let mut nodes=std::collections::HashMap::from([("entry".into(),123)]);
    std::fs::remove_file(&path).unwrap();
    assert_eq!(oldnewios_io::finish_remove(&mut nodes,"entry",std::fs::remove_file(&path)),Err(FsError::DoesNotExist));
    assert!(!nodes.contains_key("entry"));
    std::fs::write(&path,b"new cache").unwrap();nodes.insert("entry".into(),456);
    assert_eq!(oldnewios_io::finish_remove(&mut nodes,"entry",std::fs::remove_file(&path)),Ok(()));
    assert!(nodes.is_empty());
}
#[test]
fn nonempty_directory_and_permission_failures_keep_guest_entries() {
    let dir=std::env::temp_dir().join(format!("oldnewios-fs-dir-{}",std::process::id()));
    std::fs::create_dir(&dir).unwrap();let file=dir.join("child");std::fs::write(&file,b"keep").unwrap();
    let mut nodes=std::collections::HashMap::from([("entry".into(),123)]);
    assert_eq!(oldnewios_io::finish_remove(&mut nodes,"entry",std::fs::remove_dir(&dir)),Err(FsError::DirectoryNotEmpty));
    assert_eq!(nodes.get("entry"),Some(&123));
    assert_eq!(oldnewios_io::finish_remove(&mut nodes,"entry",Err(std::io::Error::from(std::io::ErrorKind::PermissionDenied))),Err(FsError::AccessDenied));
    assert_eq!(nodes.get("entry"),Some(&123));assert_eq!(std::fs::read(&file).unwrap(),b"keep");
    std::fs::remove_file(file).unwrap();std::fs::remove_dir(dir).unwrap();
}
