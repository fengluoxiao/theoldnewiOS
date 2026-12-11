//! Synthetic shared trees. No Apple resources are bundled into this test.
fn ci_verify_shared_system_resources() {
    use crate::fs::{Fs, GuestPath};
    let base = std::env::temp_dir().join(format!("oldnewios-shared-pack-{}", std::process::id()));
    if base.exists() {
        std::fs::remove_dir_all(&base).unwrap();
    }
    std::fs::create_dir(&base).unwrap();
    let source = base.join("source");
    let imported = base.join("imported");
    let mut variants = Vec::new();
    for (id, version, value) in [
        ("os3", "3.1.3", b"three".as_slice()),
        ("os9", "9.3.2", b"nine".as_slice()),
    ] {
        let root = source.join("Library/OldNewiOS/SystemResources").join(id);
        std::fs::create_dir_all(root.join("System/Library/Frameworks/Shared.framework")).unwrap();
        std::fs::create_dir_all(root.join("Library/Shared")).unwrap();
        std::fs::write(
            root.join("System/Library/Frameworks/Shared.framework/asset.bin"),
            value,
        )
        .unwrap();
        std::fs::write(root.join("Library/Shared/marker.bin"), value).unwrap();
        let mut variant = plist::Dictionary::new();
        for (k, v) in [
            ("identifier", id),
            ("osVersion", version),
            ("build", "synthetic"),
            ("architecture", "armv7"),
        ] {
            variant.insert(k.into(), plist::Value::String(v.into()));
        }
        variants.push(plist::Value::Dictionary(variant));
    }
    let mut manifest = plist::Dictionary::new();
    manifest.insert("schemaVersion".into(), plist::Value::Integer(1u32.into()));
    manifest.insert("kind".into(), plist::Value::String("system".into()));
    manifest.insert(
        "name".into(),
        plist::Value::String("Synthetic shared resource pack".into()),
    );
    manifest.insert("variants".into(), plist::Value::Array(variants));
    plist::Value::Dictionary(manifest.clone())
        .to_file_xml(source.join(SYSTEM_MANIFEST))
        .unwrap();
    import_system_pack(&source, &imported).unwrap();
    assert_eq!(system_variants(&imported).unwrap(), vec!["os3", "os9"]);
    let mut fs = Fs::new_fake_fs();
    let selected = imported.join("Library/OldNewiOS/SystemResources/os9");
    mount(&mut fs.root, &selected).unwrap();
    let asset = GuestPath::new("/System/Library/Frameworks/Shared.framework/asset.bin");
    assert_eq!(fs.read(asset).unwrap(), b"nine");
    assert!(fs.write(asset, b"wrong").is_err());
    let app = base.join("app");
    std::fs::create_dir_all(app.join("Library/OnlyApp")).unwrap();
    std::fs::write(app.join("Library/OnlyApp/extra.bin"), b"extra").unwrap();
    mount_additions(&mut fs.root, &app).unwrap();
    assert_eq!(
        fs.read(GuestPath::new("/Library/OnlyApp/extra.bin"))
            .unwrap(),
        b"extra"
    );
    assert_eq!(fs.read(asset).unwrap(), b"nine");
    let collision = base.join("collision");
    std::fs::create_dir_all(collision.join("System/Library/Frameworks/Shared.framework")).unwrap();
    std::fs::write(
        collision.join("System/Library/Frameworks/Shared.framework/asset.bin"),
        b"override",
    )
    .unwrap();
    assert!(mount_additions(&mut fs.root, &collision).is_err());
    assert_eq!(fs.read(asset).unwrap(), b"nine");
    manifest.insert("kind".into(), plist::Value::String("application".into()));
    plist::Value::Dictionary(manifest)
        .to_file_xml(source.join(SYSTEM_MANIFEST))
        .unwrap();
    let rejected = base.join("rejected");
    assert!(import_system_pack(&source, &rejected).is_err());
    assert!(!rejected.exists());
    std::fs::remove_dir_all(base).unwrap();
    eprintln!("[CI-SHARED-SYSTEM-RESOURCES] native iOS27 multi-version import, isolated selected tree, read-only files, additive application data, conflict rejection and failed-import cleanup passed");
}
