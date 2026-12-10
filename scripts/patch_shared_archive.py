"""Keep decoded IPA buffers shared without Vec-to-Rc payload copies."""


def apply(root, replace_once):
    path = root / 'src/fs/bundle.rs'
    replace_once(path, 'type DecompressedFile = Rc<[u8]>;', '''mod oldnewios_shared;
use oldnewios_shared::SharedArchiveBytes as DecompressedFile;''')
    replace_once(path, '''                    let size = file.size();
                    let mut buf = Vec::new();''', '''                    let size = file.size();
                    let mut buf = Vec::new();
                    // A known decoded size avoids geometric growth retaining
                    // unnecessary spare capacity in the shared resource cache.
                    // Reservation failure leaves the ordinary Read path intact.
                    if let Ok(expected) = usize::try_from(size) {
                        let _ = buf.try_reserve_exact(expected);
                    }''')
    replace_once(path, '                    Rc::from(buf)', '                    DecompressedFile::from(buf)')
    replace_once(path, '                    Rc::from(Vec::new())', '                    DecompressedFile::from(Vec::new())')
    replace_once(path, '        let cached_file = Rc::clone(archive_cache.get(&self.index).unwrap());',
                 '        let cached_file = archive_cache.get(&self.index).unwrap().clone();')
