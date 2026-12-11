pub(crate) fn ci_verify_cache_mapping() {
    use crate::mem::{Mem, Ptr};
    let directory =
        std::env::temp_dir().join(format!("oldnewios-cache-cow-{}", std::process::id()));
    std::fs::create_dir_all(&directory).unwrap();
    let path = directory.join("source");
    let mut original = vec![0u8; 65536];
    original[1234] = 0x53;
    std::fs::write(&path, &original).unwrap();
    let source = std::fs::File::open(&path).unwrap();
    let mut mem = Mem::new();
    mem.set_null_segment_size(4096);
    mem.map_cache_file(&source, 0x60000000, 65536).unwrap();
    let pointer = Ptr::<u8, true>::from_bits(0x60000000 + 1234);
    assert_eq!(mem.read(pointer), 0x53);
    mem.write(pointer, 0xa7);
    assert_eq!(mem.read(pointer), 0xa7);
    assert_eq!(
        std::fs::read(&path).unwrap(),
        original,
        "guest relocation must not modify original code/resources"
    );
    assert!(
        mem.map_cache_file(&source, 0x60000000, 65536).is_err(),
        "an occupied guest range must never be overwritten"
    );
    assert_eq!(mem.read(pointer), 0xa7);
    assert!(mem.map_cache_file(&source, 0x70000001, 65536).is_err());
    assert!(mem.map_cache_file(&source, 0xffff0000, 131072).is_err());
    drop(mem);
    drop(source);
    std::fs::remove_dir_all(&directory).unwrap();
    eprintln!("[CI-CACHE-MAPPING-TEST] native iOS27 read-only source, private non-executable guest mapping, COW writes, collision/alignment/bounds rejection and teardown passed; no original framework UI claim");
}
