#[path = "../../../runtime/src/mach_o/shared_cache.rs"]
mod shared_cache;
fn main() -> std::io::Result<()> {
    let path = std::env::args()
        .nth(1)
        .expect("path to read-only ARM32 shared cache");
    let mut source = std::fs::File::open(path)?;
    let index = shared_cache::Index::read(&mut source)?;
    let locations = index.rebase_locations(&mut source)?;
    println!("Static cache metadata only: {} images, {} mappings, {} pointer relocation locations; no guest execution",index.images.len(),index.mappings.len(),locations.len());
    if std::env::args().any(|arg| arg == "--all") {
        let mut seen = std::collections::HashSet::new();
        let mut stubs = 0;
        for image in &index.images {
            if !seen.insert(image.address) {
                continue;
            }
            let layout = index.layout(&mut source, &image.path).map_err(|error| {
                std::io::Error::new(error.kind(), format!("{}: {error}", image.path))
            })?;
            stubs += layout.stubs.len();
        }
        println!("All {} physical image metadata tables and {stubs} import-stub records validated; no execution or UI claim",seen.len());
        return Ok(());
    }
    for path in std::env::args().skip(2) {
        let image = index.image(&path).ok_or_else(|| {
            std::io::Error::new(std::io::ErrorKind::NotFound, "framework not in cache")
        })?;
        println!(
            "{} header VA={:#x} file={:#x}",
            image.path,
            image.address,
            index.file_offset(image.address, 28)?
        );
        let layout = index.layout(&mut source, &path)?;
        println!(
            "{} original sections, {} dependencies, {} exports (metadata only)",
            layout.sections.len(),
            layout.dependencies.len(),
            layout.exports.len()
        );
        println!(
            "{} import stubs, {} have names; sizes {:?} (static metadata only)",
            layout.stubs.len(),
            layout
                .stubs
                .iter()
                .filter(|stub| stub.symbol.is_some())
                .count(),
            layout
                .stubs
                .iter()
                .map(|stub| stub.size)
                .collect::<std::collections::BTreeSet<_>>()
        );
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::shared_cache::Index;
    use std::io::Cursor;
    fn put32(b: &mut [u8], o: usize, v: u32) {
        b[o..o + 4].copy_from_slice(&v.to_le_bytes());
    }
    fn put64(b: &mut [u8], o: usize, v: u64) {
        b[o..o + 8].copy_from_slice(&v.to_le_bytes());
    }
    fn fixture() -> Vec<u8> {
        let mut b = vec![0; 8192];
        b[..16].copy_from_slice(b"dyld_v1   armv7\0");
        put32(&mut b, 16, 128);
        put32(&mut b, 20, 1);
        put32(&mut b, 24, 160);
        put32(&mut b, 28, 1);
        put64(&mut b, 128, 0x20000000);
        put64(&mut b, 136, 4096);
        put64(&mut b, 144, 0);
        put32(&mut b, 156, 3);
        put64(&mut b, 160, 0x20000200);
        put32(&mut b, 184, 256);
        b[256..265].copy_from_slice(b"/Test/UI\0");
        put64(&mut b, 56, 4096);
        put64(&mut b, 64, 156);
        for (o, v) in [(0, 1), (4, 24), (8, 1), (12, 28), (16, 1), (20, 128)] {
            put32(&mut b, 4096 + o, v);
        }
        b[4096 + 28] = 0b10000001;
        b[4096 + 28 + 127] = 0b10000000;
        b
    }
    fn macho_fixture() -> Vec<u8> {
        let mut b = fixture();
        put32(&mut b, 512, 0xfeedface);
        put32(&mut b, 516, 12);
        put32(&mut b, 528, 1);
        put32(&mut b, 532, 48);
        put32(&mut b, 540, 0x80000022);
        put32(&mut b, 544, 48);
        let trie = [0, 1, b'_', b'V', b'i', b'e', b'w', 0, 9, 3, 0, 0x80, 2, 0];
        put32(&mut b, 580, 4352);
        put32(&mut b, 584, trie.len() as u32);
        b[4352..4352 + trie.len()].copy_from_slice(&trie);
        b
    }
    fn stubs_fixture() -> Vec<u8> {
        let mut b = macho_fixture();
        put32(&mut b, 528, 4);
        put32(&mut b, 532, 48 + 124 + 24 + 80);
        let segment = 588;
        put32(&mut b, segment, 1);
        put32(&mut b, segment + 4, 124);
        put32(&mut b, segment + 48, 1);
        let section = segment + 56;
        b[section..section + 7].copy_from_slice(b"__stubs");
        b[section + 16..section + 22].copy_from_slice(b"__TEXT");
        put32(&mut b, section + 32, 0x20000380);
        put32(&mut b, section + 36, 24);
        put32(&mut b, section + 56, 8);
        put32(&mut b, section + 64, 12);
        let symbols = segment + 124;
        for (o, v) in [(0, 2), (4, 24), (8, 4700), (12, 2), (16, 4800), (20, 16)] {
            put32(&mut b, symbols + o, v)
        }
        let dynamic = symbols + 24;
        put32(&mut b, dynamic, 11);
        put32(&mut b, dynamic + 4, 80);
        put32(&mut b, dynamic + 56, 4900);
        put32(&mut b, dynamic + 60, 2);
        put32(&mut b, 4700, 1);
        put32(&mut b, 4712, 8);
        b[4800..4816].copy_from_slice(b"\0_first\0_second\0");
        put32(&mut b, 4900, 0);
        put32(&mut b, 4904, 1);
        b
    }
    #[test]
    fn cached_import_stubs_keep_symbol_identity_and_reject_invalid_indices() {
        let mut source = Cursor::new(stubs_fixture());
        let index = Index::read(&mut source).unwrap();
        let layout = index.layout(&mut source, "/Test/UI").unwrap();
        assert_eq!(layout.stubs.len(), 2);
        assert_eq!(layout.stubs[0].address, 0x20000380);
        assert_eq!(layout.stubs[1].size, 12);
        assert_eq!(layout.stubs[0].symbol.as_deref(), Some("_first"));
        assert_eq!(layout.stubs[1].symbol.as_deref(), Some("_second"));
        for (offset, value) in [
            (4904, 2),
            (4712, u32::MAX),
            (588 + 56 + 64, 0),
            (588 + 124 + 24 + 60, 1),
        ] {
            let mut b = stubs_fixture();
            put32(&mut b, offset, value);
            let mut source = Cursor::new(b);
            let index = Index::read(&mut source).unwrap();
            assert!(
                index.layout(&mut source, "/Test/UI").is_err(),
                "malformed stub field at {offset}"
            );
        }
    }
    #[test]
    fn image_layout_reads_global_cache_offsets_and_relative_exports() {
        let mut source = Cursor::new(macho_fixture());
        let index = Index::read(&mut source).unwrap();
        let layout = index.layout(&mut source, "/Test/UI").unwrap();
        assert_eq!(layout.image.path, "/Test/UI");
        match layout.exports.get("_View").unwrap() {
            super::shared_cache::ExportValue::Address {
                value,
                flags,
                resolver,
            } => {
                assert_eq!(*value, 0x20000300);
                assert_eq!(*flags, 0);
                assert!(resolver.is_none());
            }
            _ => panic!("wrong export kind"),
        }
    }
    #[test]
    fn invalid_commands_and_cyclic_export_nodes_fail_closed() {
        let mut b = macho_fixture();
        put32(&mut b, 544, 0);
        let mut source = Cursor::new(b);
        let index = Index::read(&mut source).unwrap();
        assert!(index.layout(&mut source, "/Test/UI").is_err());
        let mut b = macho_fixture();
        b[4352 + 8] = 0;
        let mut source = Cursor::new(b);
        let index = Index::read(&mut source).unwrap();
        assert!(index.layout(&mut source, "/Test/UI").is_err());
        let mut b = macho_fixture();
        put32(&mut b, 580, 8191);
        put32(&mut b, 584, 14);
        let mut source = Cursor::new(b);
        let index = Index::read(&mut source).unwrap();
        assert!(index.layout(&mut source, "/Test/UI").is_err());
    }
    #[test]
    fn metadata_and_bitmaps_preserve_original_addresses() {
        let mut source = Cursor::new(fixture());
        let index = Index::read(&mut source).unwrap();
        assert_eq!(index.image("/Test/UI").unwrap().address, 0x20000200);
        assert_eq!(index.file_offset(0x20000210, 4).unwrap(), 0x210);
        assert!(index.file_offset(0x20000ffe, 4).is_err());
        assert_eq!(
            index.rebase_locations(&mut source).unwrap(),
            [0x20000000, 0x2000001c, 0x20000ffc]
        );
    }
    #[test]
    fn invalid_tables_and_64_bit_cache_cannot_be_accepted_as_arm32() {
        let mut b = fixture();
        b[..16].copy_from_slice(b"dyld_v1   arm64\0");
        assert!(Index::read(&mut Cursor::new(b)).is_err());
        let mut b = fixture();
        put32(&mut b, 20, u32::MAX);
        assert!(Index::read(&mut Cursor::new(b)).is_err());
        let mut b = fixture();
        put64(&mut b, 128, 0xfffff000);
        put64(&mut b, 136, 8192);
        assert!(Index::read(&mut Cursor::new(b)).is_err());
    }
    #[test]
    fn rebases_reject_wrong_page_counts_and_invalid_bitmap_indices() {
        let mut b = fixture();
        put32(&mut b, 4096 + 8, 2);
        let mut source = Cursor::new(b);
        let index = Index::read(&mut source).unwrap();
        assert!(index.rebase_locations(&mut source).is_err());
        let mut b = fixture();
        b[4096 + 24] = 1;
        let mut source = Cursor::new(b);
        let index = Index::read(&mut source).unwrap();
        assert!(index.rebase_locations(&mut source).is_err());
    }
    #[test]
    fn image_paths_and_mapping_reads_must_stay_inside_the_source() {
        let mut b = fixture();
        put32(&mut b, 184, 8191);
        b[8191] = b'x';
        assert!(Index::read(&mut Cursor::new(b)).is_err());
        let mut b = fixture();
        put64(&mut b, 144, u64::MAX);
        assert!(Index::read(&mut Cursor::new(b)).is_err());
    }
}
