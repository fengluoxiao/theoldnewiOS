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
