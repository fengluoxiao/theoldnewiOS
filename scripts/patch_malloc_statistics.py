"""Report the real shared guest allocation pool through Darwin's ARM32 ABI."""


def apply(root, replace_once):
    path = root / 'src/mem/allocator.rs'
    replace_once(path, '    used_chunks: ChunkMap,', '''    used_chunks: ChunkMap,
    occupied_blocks: u32,
    occupied_bytes: u64,
    peak_occupied_bytes: u64,''')
    replace_once(path, '            used_chunks,\n            unused_chunks,', '''            used_chunks,
            occupied_blocks: 1,
            occupied_bytes: u64::from(main_thread_stack.size.get()),
            peak_occupied_bytes: u64::from(main_thread_stack.size.get()),
            unused_chunks,''')
    for variable in ['chunk', 'alloc']:
        before = f'        self.used_chunks.insert({variable});'
        replace_once(path, before, before + f'''
        self.occupied_blocks += 1;
        self.occupied_bytes += u64::from({variable}.size.get());
        self.peak_occupied_bytes = self.peak_occupied_bytes.max(self.occupied_bytes);''')
    before = '        if let Some(adjacent) = self\n            .unused_chunks'
    replace_once(path, before, '''        self.occupied_blocks -= 1;
        self.occupied_bytes -= u64::from(freed.size.get());

''' + before)
    before = '    pub fn is_known_allocation(&self, base: VAddr) -> bool {'
    replace_once(path, before, '''    // Zones currently share this one allocation pool, including reserved
    // guest mappings. Report that actual pool consistently for every zone;
    // host-process RSS and host pointers are not guest malloc statistics.
    pub fn allocation_statistics(&self) -> [u32; 4] {
        let narrow = |value: u64| value.min(u64::from(u32::MAX)) as u32;
        [self.occupied_blocks, narrow(self.occupied_bytes),
            narrow(self.peak_occupied_bytes), narrow(self.occupied_bytes)]
    }

''' + before)
    path = root / 'src/mem.rs'
    before = '    pub fn is_known_allocation(&self, addr: VAddr) -> bool {'
    replace_once(path, before, '''    pub fn allocation_statistics(&self) -> [u32; 4] {
        self.allocator.allocation_statistics()
    }

''' + before)
    path = root / 'src/libc/malloc.rs'
    before = 'pub const FUNCTIONS: FunctionExports = &['
    replace_once(path, before, '''// malloc_statistics_t uses one unsigned and three size_t fields. All four
// fields are 32-bit in the guest, regardless of the native host's word size.
fn malloc_zone_statistics(env: &mut Environment, _zone: MutPtr<malloc_zone_t>, output: MutPtr<u32>) {
    if output.is_null() { return; }
    for (index, value) in env.mem.allocation_statistics().into_iter().enumerate() {
        env.mem.write(output + index as u32, value);
    }
}

''' + before + '\n    export_c_func!(malloc_zone_statistics(_, _)),')
