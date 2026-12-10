// Native iOS27 file metadata does not allocate or inflate ZIP asset bodies.
pub(crate) fn ci_check_ipa_metadata() {
    use std::io::{Read, Seek, Write};
    let decoded = vec![0x7bu8; 1024 * 1024];
    let original_address = decoded.as_ptr();
    let shared = DecompressedFile::from(decoded);
    assert_eq!(
        shared.as_ref().as_ptr(),
        original_address,
        "sharing copied the decoded payload"
    );
    let another = shared.clone();
    drop(shared);
    assert_eq!(another.as_ref().as_ptr(), original_address);
    assert_eq!(another.as_ref()[another.len() - 1], 0x7b);
    drop(another);
    let path =
        std::env::temp_dir().join(format!("oldnewios-ipa-metadata-{}.zip", std::process::id()));
    let file = std::fs::File::create(&path).unwrap();
    let mut writer = zip::ZipWriter::new(file);
    let options = zip::write::FileOptions::default()
        .compression_method(zip::CompressionMethod::Deflated)
        .last_modified_time(zip::DateTime::from_date_and_time(2020, 2, 3, 4, 5, 6).unwrap());
    writer
        .start_file("Payload/Metadata.app/asset.data", options)
        .unwrap();
    let mut block = [0u8; 65536];
    for index in 0..128 {
        block.fill(index as u8);
        writer.write_all(&block).unwrap();
    }
    writer.finish().unwrap();
    let archive = ZipArchive::new(std::fs::File::open(&path).unwrap()).unwrap();
    let reference = IpaFileRef {
        archive: Rc::new(RefCell::new(archive)),
        archive_files_cache: Rc::new(RefCell::new(HashMap::new())),
        metadata_map: Rc::new(RefCell::new(HashMap::new())),
        index: 0,
    };
    let started = std::time::Instant::now();
    for _ in 0..100 {
        assert_eq!(reference.get_size(), 8 * 1024 * 1024);
        assert!(reference.get_last_modified() > 1_577_836_800);
    }
    let metadata_us = started.elapsed().as_micros();
    assert_eq!(
        reference.archive_files_cache.borrow().len(),
        0,
        "metadata must not inflate an 8MiB asset"
    );
    assert_eq!(reference.metadata_map.borrow().len(), 1);
    let mut first = reference.open();
    let mut second = reference.open();
    let mut bytes = [0u8; 32];
    first.read_exact(&mut bytes).unwrap();
    assert_eq!(bytes, [0; 32]);
    assert_eq!(second.seek(std::io::SeekFrom::Current(0)).unwrap(), 0);
    assert_eq!(reference.archive_files_cache.borrow().len(), 1);
    assert!(
        std::ptr::eq(
            first.file.get_ref().as_ref().as_ptr(),
            second.file.get_ref().as_ref().as_ptr()
        ),
        "reads retain one shared decode"
    );
    second.seek(std::io::SeekFrom::Start(65530)).unwrap();
    second.read_exact(&mut bytes).unwrap();
    assert_eq!(&bytes[..6], &[0; 6]);
    assert_eq!(&bytes[6..], &[1; 26]);
    assert_eq!(first.seek(std::io::SeekFrom::Current(0)).unwrap(), 32);
    drop(first);
    second.seek(std::io::SeekFrom::End(-32)).unwrap();
    second.read_exact(&mut bytes).unwrap();
    assert_eq!(bytes, [127; 32]);
    assert_eq!(reference.get_size(), 8 * 1024 * 1024);
    drop((second, reference));
    std::fs::remove_file(path).unwrap();
    eprintln!("[CI-IPA-METADATA-TEST] native iOS27 repeated ZIP attributes leave payload cache empty; original reads, shared decode and independent cursors passed; metadata_us={metadata_us}");
    eprintln!("[CI-IPA-SHARED-BUFFER-TEST] native iOS27 decoded buffer ownership keeps its original address, reopened ZIP resources share one payload, cursors seek across blocks and survive another reader closing");
}
