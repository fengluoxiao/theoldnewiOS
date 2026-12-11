// Actual iOS27-host filesystem import/mount and guest Foundation calls.
pub(crate) fn ci_verify(env: &mut crate::Environment) {
    use crate::abi::CallFromHost;
    use crate::fs::{Fs, GuestPath};
    use crate::objc::{id, msg, msg_class, release};
    let saved = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let base =
        std::env::temp_dir().join(format!("oldnewios-resource-probe-{}", std::process::id()));
    if base.exists() {
        std::fs::remove_dir_all(&base).unwrap();
    }
    std::fs::create_dir(&base).unwrap();
    let source = base.join("folder");
    std::fs::create_dir_all(source.join("Library/SharedUI/js")).unwrap();
    std::fs::write(
        source.join("Library/SharedUI/js/index.js"),
        b"real-resource-data",
    )
    .unwrap();
    let folder = base.join("imported-folder");
    assert!(import_pack(&source, &folder).unwrap() > 0);
    let mut fs = Fs::new_fake_fs();
    mount(&mut fs.root, &folder).unwrap();
    let path = GuestPath::new("/Library/SharedUI/js/index.js");
    assert_eq!(fs.read(path).unwrap(), b"real-resource-data");
    assert!(fs.write(path, b"modified").is_err());
    assert!(fs
        .write(GuestPath::new("/Library/SharedUI/new.bin"), b"new")
        .is_err());
    assert!(
        !env.fs.exists(path),
        "imported resources must not leak to another guest"
    );
    let archive = base.join("valid.zip");
    let mut zip = zip::ZipWriter::new(std::fs::File::create(&archive).unwrap());
    zip.start_file(
        "Library/SharedUI/manifest.json",
        zip::write::FileOptions::default(),
    )
    .unwrap();
    zip.write_all(b"{}").unwrap();
    zip.finish().unwrap();
    let imported = base.join("imported-zip");
    assert_eq!(import_pack(&archive, &imported).unwrap(), 1);
    let archive = base.join("traversal.zip");
    let mut zip = zip::ZipWriter::new(std::fs::File::create(&archive).unwrap());
    zip.start_file("../escape", zip::write::FileOptions::default())
        .unwrap();
    zip.write_all(b"bad").unwrap();
    zip.finish().unwrap();
    let bad = base.join("rejected");
    assert!(import_pack(&archive, &bad).is_err());
    assert!(!bad.exists());
    assert!(!base.join("escape").exists());
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let f = env
        .dyld
        .create_proc_address(
            &mut env.mem,
            &mut env.cpu,
            "_NSSearchPathForDirectoriesInDomains",
        )
        .unwrap();
    for (mask, expected) in [(2u32, "/Library"), (8u32, "/System/Library")] {
        let paths: id = f.call_from_host(env, (5u32, mask, true));
        let count: u32 = msg![env;paths count];
        assert_eq!(count, 1);
        let path: id = msg![env;paths objectAtIndex:0u32];
        assert_eq!(
            crate::frameworks::foundation::ns_string::to_rust_string(env, path),
            expected
        );
    }
    let paths: id = f.call_from_host(env, (5u32, 3u32, true));
    let count: u32 = msg![env;paths count];
    assert_eq!(count, 2);
    let user: id = msg![env;paths objectAtIndex:0u32];
    assert_eq!(
        crate::frameworks::foundation::ns_string::to_rust_string(env, user),
        env.fs.home_directory().join("Library").as_str()
    );
    ci_verify_shared_system_resources();
    release(env, pool);
    std::fs::remove_dir_all(base).unwrap();
    env.cpu.regs_mut().copy_from_slice(&saved);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-RESOURCE-PACK-TEST] native iOS27 ZIP/folder import, readonly guest reads, isolation, traversal rejection and Foundation Library domains passed; Music UI is separate");
}
