"""Honor fixed guest mappings and release only the pages requested by munmap."""


def apply(root, replace_once):
    path = root / 'src/mem/allocator.rs'
    before = '    pub fn reserve(&mut self, chunk: Chunk) {'
    replace_once(path, before, '''    pub fn can_reserve_mapping(&self, base: VAddr, size: GuestUSize) -> bool {
        let requested = Chunk::new(base, size);
        self.unused_chunks.iter().any(|chunk| chunk.trisect_by(requested).is_some())
    }

    pub fn try_reserve_mapping(&mut self, base: VAddr, size: GuestUSize) -> bool {
        if !self.can_reserve_mapping(base, size) { return false; }
        self.reserve(Chunk::new(base, size));
        true
    }

    /// Split an owned mapping allocation before freeing its middle pages.
    /// Every remaining extent stays in the allocator's used set.
    pub fn release_mapping_range(&mut self, owner: VAddr, base: VAddr, size: GuestUSize) -> bool {
        let Some(old_size) = self.used_chunks.get_size_with_base(owner) else { return false; };
        let old = Chunk::new(owner, old_size.get());
        let middle = Chunk::new(base, size);
        let Some((before, after)) = old.trisect_by(middle) else { return false; };
        self.used_chunks.remove_with_base(owner).unwrap();
        self.occupied_blocks -= 1;
        self.occupied_bytes -= u64::from(old_size.get());
        for piece in [before, Some(middle), after].into_iter().flatten() {
            self.used_chunks.insert(piece);
            self.occupied_blocks += 1;
            self.occupied_bytes += u64::from(piece.size.get());
        }
        let freed = self.free(base);
        assert_eq!(freed, size);
        true
    }

''' + before)
    # Merge all compatible neighbours, not just one. A hole produced by a
    # partial unmap must be reusable after both surrounding extents are freed.
    source = path.read_text(encoding='utf-8')
    start = source.index('        if let Some(adjacent) = self\n            .unused_chunks')
    end = source.index('\n        freed.size.get()', start)
    source = source[:start] + '''        let mut combined = freed;
        loop {
            let adjacent = self.unused_chunks.remove_with_base(combined.last_byte() + 1)
                .or_else(|| self.unused_chunks.remove_with_end(combined.base));
            let Some(adjacent) = adjacent else { break; };
            let base = combined.base.min(adjacent.base);
            let size = combined.size.get() + adjacent.size.get();
            if size >= PAGE_SIZE && base & PAGE_SIZE_ALIGN_MASK != 0 {
                self.unused_chunks.insert(adjacent);
                break;
            }
            combined = Chunk::new(base, size);
        }
        self.unused_chunks.insert(combined);
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
    path = root / 'src/mem.rs'
    before = '    pub fn calloc(&mut self, size: GuestUSize) -> MutVoidPtr {'
    replace_once(path, before, '''    pub fn allocate_mapping(&mut self, size: GuestUSize) -> Option<MutVoidPtr> {
        let base = self.allocator.alloc(size);
        if base == 0 { return None; }
        let ptr = Ptr::from_bits(base);
        self.bytes_at_mut(ptr.cast(), size).fill(0);
        Some(ptr)
    }

    pub fn can_reserve_mapping(&self, base: VAddr, size: GuestUSize) -> bool {
        self.allocator.can_reserve_mapping(base, size)
    }

    pub fn reserve_mapping(&mut self, base: VAddr, size: GuestUSize) -> bool {
        self.allocator.try_reserve_mapping(base, size)
    }

    pub fn release_mapping_range(&mut self, owner: VAddr, base: VAddr, size: GuestUSize) -> bool {
        if !self.allocator.release_mapping_range(owner, base, size) { return false; }
        if self.zero_memory_on_free {
            self.bytes_at_mut(Ptr::from_bits(base), size).fill(0);
        }
        true
    }

''' + before)
    path = root / 'src/libc/mmap.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('use std::collections::HashMap;')
    end = source.index('fn madvise(', start)
    source = source[:start] + '''use std::collections::BTreeMap;

const MAP_ANON: i32 = 0x1000;
const MAP_FIXED: i32 = 0x10;
const MAP_PRIVATE: i32 = 2;
const MAP_SHARED: i32 = 1;
const MAP_FAILED: MutVoidPtr = MutVoidPtr::from_bits(u32::MAX);

#[derive(Default)]
pub struct State {
    // Each extent is also one real allocator allocation. Fixed replacement
    // reuses these extents; partial unmap splits both maps consistently.
    allocations: BTreeMap<u32, GuestUSize>,
}

fn page_length(len: u32) -> Option<u32> {
    if len == 0 { return None; }
    len.checked_add(PAGE_SIZE_ALIGN_MASK).map(|value| value & !PAGE_SIZE_ALIGN_MASK)
}

fn failure(env: &mut Environment, error: i32) -> MutVoidPtr {
    set_errno(env, error);
    MAP_FAILED
}

fn mmap(env: &mut Environment, addr: MutVoidPtr, len: GuestUSize, prot: i32,
        flags: i32, fd: FileDescriptor, offset: off_t) -> MutVoidPtr {
    use crate::libc::errno::{ENOMEM, EBADF};
    let Some(length) = page_length(len) else { return failure(env, EINVAL); };
    if ![MAP_PRIVATE, MAP_SHARED].contains(&(flags & 3)) || prot & !7 != 0 {
        return failure(env, EINVAL);
    }
    let anonymous = flags & MAP_ANON != 0;
    if !anonymous && (offset < 0 || offset as u64 & u64::from(PAGE_SIZE_ALIGN_MASK) != 0) {
        return failure(env, EINVAL);
    }
    // Validate the file before changing an existing fixed mapping. pread
    // below preserves the descriptor's original position.
    if !anonymous && posix_io::lseek(env, fd, 0, posix_io::SEEK_CUR) == -1 {
        return failure(env, EBADF);
    }
    let fixed = flags & MAP_FIXED != 0;
    let mut new_extents = Vec::new();
    let ptr = if fixed {
        let base = addr.to_bits();
        if base == 0 || base & PAGE_SIZE_ALIGN_MASK != 0 { return failure(env, EINVAL); }
        let Some(end) = base.checked_add(length) else { return failure(env, ENOMEM); };
        let mut cursor = base;
        for (&start, &size) in &env.libc_state.mmap.allocations {
            let finish = start + size;
            if finish <= cursor { continue; }
            if start >= end { break; }
            if cursor < start { new_extents.push((cursor, start - cursor)); }
            cursor = cursor.max(finish.min(end));
        }
        if cursor < end { new_extents.push((cursor, end - cursor)); }
        // Reject collisions with ordinary malloc, stacks and loaded images.
        // Never alias them or pretend the requested fixed address was mapped.
        if new_extents.iter().any(|&(start, size)| !env.mem.can_reserve_mapping(start, size)) {
            return failure(env, ENOMEM);
        }
        for &(start, size) in &new_extents {
            assert!(env.mem.reserve_mapping(start, size));
            env.libc_state.mmap.allocations.insert(start, size);
        }
        env.mem.bytes_at_mut(addr.cast(), length).fill(0);
        addr
    } else {
        let Some(ptr) = env.mem.allocate_mapping(length) else { return failure(env, ENOMEM); };
        env.libc_state.mmap.allocations.insert(ptr.to_bits(), length);
        new_extents.push((ptr.to_bits(), length));
        ptr
    };
    env.cpu.invalidate_cache_range(ptr.to_bits(), length);
    if !anonymous {
        let count = posix_io::pread(env, fd, ptr, len, offset);
        if count < 0 {
            for (base, size) in new_extents {
                let _ = munmap(env, MutVoidPtr::from_bits(base), size);
            }
            return failure(env, EIO);
        }
    }
    set_errno(env, 0);
    log_dbg!("mmap({:?}, {}, {:#x}, {:#x}, {}, {}) -> {:?}", addr, len, prot, flags, fd, offset, ptr);
    ptr
}

fn munmap(env: &mut Environment, addr: MutVoidPtr, len: GuestUSize) -> i32 {
    let Some(length) = page_length(len) else { set_errno(env, EINVAL); return -1; };
    let base = addr.to_bits();
    let Some(end) = base.checked_add(length) else { set_errno(env, EINVAL); return -1; };
    if base & PAGE_SIZE_ALIGN_MASK != 0 { set_errno(env, EINVAL); return -1; }
    let overlaps: Vec<_> = env.libc_state.mmap.allocations.iter()
        .filter(|(&start, &size)| start < end && start + size > base)
        .map(|(&start, &size)| (start, size)).collect();
    for (owner, size) in overlaps {
        let old_end = owner + size;
        let first = owner.max(base);
        let last = old_end.min(end);
        assert!(env.mem.release_mapping_range(owner, first, last - first));
        env.cpu.invalidate_cache_range(first, last - first);
        env.libc_state.mmap.allocations.remove(&owner);
        if owner < first { env.libc_state.mmap.allocations.insert(owner, first - owner); }
        if last < old_end { env.libc_state.mmap.allocations.insert(last, old_end - last); }
    }
    set_errno(env, 0);
    0
}

''' + source[end:]
    source = source.replace('FileDescriptor, SEEK_SET', 'FileDescriptor')
    path.write_text(source, encoding='utf-8', newline='\n')
