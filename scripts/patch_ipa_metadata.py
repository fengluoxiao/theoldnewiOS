"""Read ZIP file attributes without inflating asset payloads into the heap."""


def apply(root, replace_once):
    path = root / 'src/fs/bundle.rs'
    replace_once(path, '    pub fn get_last_modified(&self) -> time_t {', '''    fn cache_metadata(&self) {
        if self.metadata_map.borrow().contains_key(&self.index) { return; }
        let metadata = {
            let mut archive = self.archive.borrow_mut();
            let file = archive.by_index(self.index).expect("Could not read IPA entry metadata");
            let modified = file.last_modified();
            let date = tm::from(modified.year(), modified.month(), modified.day(),
                                modified.hour(), modified.minute(), modified.second());
            ArchivedFileMetadata {
                last_modified: calendar_date_to_timestamp(date).into(),
                size: file.size(),
            }
        };
        self.metadata_map.borrow_mut().insert(self.index, metadata);
    }

    pub fn get_last_modified(&self) -> time_t {''')
    source = path.read_text(encoding='utf-8')
    before = '''            // This will force metadata loading
            // TODO: get metadata without reading the file
            _ = self.open();'''
    assert source.count(before) == 2
    source = source.replace(before, '''            // stat/fstat must not decompress or cache the resource payload.
            self.cache_metadata();''')
    path.write_text(source, encoding='utf-8', newline='\n')
