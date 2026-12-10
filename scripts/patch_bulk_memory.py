"""Validate byte ranges once, then use native bulk operations for libc memory APIs."""


def apply(root, replace_once):
    path = root / 'src/libc/string.rs'
    source = path.read_text(encoding='utf-8')

    def body(name, code):
        nonlocal source
        start = source.index('fn ' + name + '(')
        end = source.index('\n}', start) + 2
        source = source[:start] + code + source[end:]

    body('memset', '''fn memset(env: &mut Environment, dest: MutVoidPtr, ch: i32, count: GuestUSize) -> MutVoidPtr {
    if count != 0 { env.mem.bytes_at_mut(dest.cast(), count).fill(ch as u8); }
    dest
}''')
    body('__memset_chk', '''fn __memset_chk(env: &mut Environment, dest: MutVoidPtr, ch: i32, count: GuestUSize, dest_count: GuestUSize) -> MutVoidPtr {
    // Retain the existing checked-call policy and its diagnostic. All valid
    // callers use the full requested range; oversized requests remain capped.
    if count > dest_count {
        log!("Warning: __memset_chk: count {} > dest_count {}; truncating instead of aborting.", count, dest_count);
    }
    memset(env, dest, ch, count.min(dest_count))
}''')
    body('memset_pattern_inner', '''fn memset_pattern_inner(env: &mut Environment, b: MutVoidPtr, pattern: ConstVoidPtr, len: GuestUSize, pattern_len: GuestUSize) {
    assert!(matches!(pattern_len, 4 | 8 | 16));
    if len == 0 { return; }
    let mut snapshot = [0u8; 16];
    snapshot[..pattern_len as usize].copy_from_slice(env.mem.bytes_at(pattern.cast(), pattern_len));
    // Snapshot first: the supplied pattern may alias the destination.
    let destination = env.mem.bytes_at_mut(b.cast(), len);
    for chunk in destination.chunks_mut(pattern_len as usize) {
        chunk.copy_from_slice(&snapshot[..chunk.len()]);
    }
}''')
    body('memcmp', '''fn memcmp(env: &mut Environment, a: ConstVoidPtr, b: ConstVoidPtr, size: GuestUSize) -> i32 {
    if size == 0 { return 0; }
    let left = env.mem.bytes_at(a.cast(), size);
    let right = env.mem.bytes_at(b.cast(), size);
    // Slice comparison uses the host's bulk byte comparison. Return the same
    // sign convention as the previous per-byte guest-memory implementation.
    match left.cmp(right) { std::cmp::Ordering::Less => -1, std::cmp::Ordering::Equal => 0, std::cmp::Ordering::Greater => 1 }
}''')
    body('memchr', '''fn memchr(env: &mut Environment, string: ConstVoidPtr, c: i32, size: GuestUSize) -> ConstVoidPtr {
    if size == 0 { return Ptr::null(); }
    let source = env.mem.bytes_at(string.cast(), size);
    // The host pointer cannot escape this call. Only an offset within the
    // validated guest byte range is converted back into a guest pointer.
    let found = unsafe { ::libc::memchr(source.as_ptr().cast(), c, source.len()) };
    if found.is_null() { Ptr::null() } else {
        Ptr::from_bits(string.to_bits() + (found as usize - source.as_ptr() as usize) as u32)
    }
}''')
    path.write_text(source, encoding='utf-8', newline='\n')
