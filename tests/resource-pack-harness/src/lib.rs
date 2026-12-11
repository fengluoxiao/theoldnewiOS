#![allow(dead_code)]
use std::collections::HashMap;
use std::path::PathBuf;
enum FileLocation {
    Path(PathBuf),
}
enum FsNode {
    File {
        location: FileLocation,
        writeable: bool,
    },
    Directory {
        children: HashMap<String, FsNode>,
        writeable: Option<PathBuf>,
    },
}
#[path = "../../../runtime/src/fs/resource_pack.rs"]
mod resource_pack;

#[test]
fn application_resources_require_matching_identity_and_preserve_original_files() {
    let base = std::env::temp_dir().join(format!("resource-app-{}", std::process::id()));
    let source = base.join("Library/OldNewiOS/ApplicationResources/org.example.app");
    std::fs::create_dir_all(&source).unwrap();
    std::fs::write(source.join("Info.plist"),b"<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>CFBundleIdentifier</key><string>org.example.app</string><key>CFBundleExecutable</key><string>Binary</string></dict></plist>").unwrap();
    std::fs::write(source.join("Assets.car"), b"original-resource").unwrap();
    std::fs::write(source.join("Binary"), b"must-not-mount").unwrap();
    std::fs::write(source.join("keep.png"), b"supplement-must-not-win").unwrap();
    let existing = base.join("existing");
    std::fs::write(&existing, b"existing-app-file").unwrap();
    let mut root = FsNode::Directory {
        children: HashMap::from([(
            "Guest.app".into(),
            FsNode::Directory {
                children: HashMap::from([(
                    "keep.png".into(),
                    FsNode::File {
                        location: FileLocation::Path(existing.clone()),
                        writeable: false,
                    },
                )]),
                writeable: None,
            },
        )]),
        writeable: None,
    };
    resource_pack::mount_application(&mut root, &base, "org.example.app", "/Guest.app").unwrap();
    let FsNode::Directory { children, .. } = &root else {
        unreachable!()
    };
    let FsNode::Directory { children, .. } = children.get("Guest.app").unwrap() else {
        unreachable!()
    };
    assert!(!children.contains_key("Info.plist"));
    assert!(!children.contains_key("Binary"));
    let FsNode::File {
        location: FileLocation::Path(path),
        writeable,
    } = children.get("Assets.car").unwrap()
    else {
        unreachable!()
    };
    assert!(!writeable);
    assert_eq!(std::fs::read(path).unwrap(), b"original-resource");
    let FsNode::File {
        location: FileLocation::Path(path),
        ..
    } = children.get("keep.png").unwrap()
    else {
        unreachable!()
    };
    assert_eq!(path, &existing);
    assert!(resource_pack::mount_application(&mut root, &base, "..", "/Guest.app").is_err());
    std::fs::write(source.join("Info.plist"),b"<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>CFBundleIdentifier</key><string>org.other.app</string></dict></plist>").unwrap();
    assert!(
        resource_pack::mount_application(&mut root, &base, "org.example.app", "/Guest.app")
            .is_err()
    );
    std::fs::remove_dir_all(base).unwrap();
}

#[test]
#[ignore = "requires an explicitly selected local original-framework fixture"]
fn original_framework_fixture_passes_the_production_importer() {
    let source =
        PathBuf::from(std::env::var_os("OLDNEWIOS_RESOURCE_PACK_FIXTURE").expect("fixture path"));
    let base = PathBuf::from(
        std::env::var_os("OLDNEWIOS_RESOURCE_PACK_VALIDATION_ROOT").expect("validation root"),
    );
    std::fs::create_dir_all(&base).unwrap();
    let destination = base.join(format!("import-{}", std::process::id()));
    let count = resource_pack::import_pack(&source, &destination).unwrap();
    assert!(count > 1000);
    assert!(destination
        .join("Library/MusicUISupport/manifest.json")
        .is_file());
    assert!(destination
        .join("System/Library/dyld/OldNewiOSFrameworks.plist")
        .is_file());
    assert!(
        std::fs::metadata(destination.join("System/Library/dyld/dyld_shared_cache_armv7"))
            .unwrap()
            .len()
            > 500_000_000
    );
    assert!(std::fs::read_dir(&destination)
        .unwrap()
        .all(|entry| matches!(
            entry.unwrap().file_name().to_str(),
            Some("Library" | "System")
        )));
    println!("Production resource import accepted {count} files at {}; file/import evidence only, no iOS application claim",destination.display());
}

#[test]
fn zip_folder_roundtrip_and_readonly_mount() {
    use std::io::Write;
    let base = std::env::temp_dir().join(format!("resource-pack-roundtrip-{}", std::process::id()));
    std::fs::create_dir_all(base.join("source/Library/SharedUI")).unwrap();
    std::fs::write(base.join("source/Library/SharedUI/manifest.json"), b"{}").unwrap();
    assert!(resource_pack::import_pack(&base.join("source"), &base.join("folder")).unwrap() > 0);
    assert_eq!(
        std::fs::read(base.join("folder/Library/SharedUI/manifest.json")).unwrap(),
        b"{}"
    );
    let mut root = FsNode::Directory {
        children: HashMap::new(),
        writeable: None,
    };
    resource_pack::mount(&mut root, &base.join("folder")).unwrap();
    assert!(resource_pack::mount(&mut root, &base.join("folder")).is_err());
    let mut archive = zip::ZipWriter::new(std::fs::File::create(base.join("pack.zip")).unwrap());
    archive
        .start_file(
            "System/Library/SharedUI/index.js",
            zip::write::FileOptions::default(),
        )
        .unwrap();
    archive.write_all(b"script-data").unwrap();
    archive.finish().unwrap();
    assert_eq!(
        resource_pack::import_pack(&base.join("pack.zip"), &base.join("zip")).unwrap(),
        1
    );
    assert_eq!(
        std::fs::read(base.join("zip/System/Library/SharedUI/index.js")).unwrap(),
        b"script-data"
    );
    std::fs::remove_dir_all(base).unwrap();
}

#[test]
fn rejects_traversal_duplicate_and_wrong_root_without_partial_import() {
    use std::io::Write;
    let base = std::env::temp_dir().join(format!("resource-pack-invalid-{}", std::process::id()));
    std::fs::create_dir_all(&base).unwrap();
    for (index, names) in [
        vec!["../escape"],
        vec!["/absolute"],
        vec!["Library/x", "Library/x"],
        vec!["var/mobile/save"],
        vec!["Library/x", "System"],
    ]
    .into_iter()
    .enumerate()
    {
        let input = base.join(format!("{index}.zip"));
        let output = base.join(format!("out-{index}"));
        let mut archive = zip::ZipWriter::new(std::fs::File::create(&input).unwrap());
        for name in names {
            archive
                .start_file(name, zip::write::FileOptions::default())
                .unwrap();
            archive.write_all(b"test").unwrap();
        }
        archive.finish().unwrap();
        assert!(resource_pack::import_pack(&input, &output).is_err());
        assert!(!output.exists());
    }
    assert!(!base.join("escape").exists());
    std::fs::remove_dir_all(base).unwrap();
}
