// CI-only bounded observation of real guest file I/O. Never alter results.
pub(crate) fn ci_asset_io_enabled() -> bool {
    use std::sync::{LazyLock, atomic::{AtomicU32, Ordering}};
    static ENABLED: LazyLock<bool> = LazyLock::new(|| std::env::var_os("OLDNEWIOS_ASSET_IO_TRACE").is_some());
    static EVENTS: AtomicU32 = AtomicU32::new(0);
    *ENABLED && EVENTS.fetch_add(1, Ordering::Relaxed) < 4096
}
pub fn open_direct(env: &mut Environment, path: ConstPtr<u8>, flags: i32) -> FileDescriptor {
    let trace = ci_asset_io_enabled();
    let name = if trace { env.mem.cstr_at_utf8(path).ok().map(str::to_owned) } else { None };
    let result = ci_asset_open_impl(env, path, flags);
    if trace { eprintln!("[CI-ASSET-OPEN] path={name:?} flags={flags:#x} fd={result}"); }
    result
}
pub fn read(env: &mut Environment, fd: FileDescriptor, buffer: MutVoidPtr, size: GuestUSize) -> GuestISize {
    let trace = ci_asset_io_enabled();
    let (name, offset) = if trace {
        use std::io::Seek;
        env.libc_state.posix_io.file_for_fd(fd)
            .map(|file| (file.path.clone(), file.file.stream_position().ok()))
            .unwrap_or_default()
    } else { (None, None) };
    let result = ci_asset_read_impl(env, fd, buffer, size);
    if trace {
        let sample_len = (result.max(0) as u32).min(65536);
        let bytes = env.mem.get_bytes_fallible(buffer.cast_const(), sample_len).unwrap_or(&[]);
        let hash = bytes.iter().fold(2166136261u32, |hash, byte| (hash ^ u32::from(*byte)).wrapping_mul(16777619));
        let prefix = &bytes[..bytes.len().min(32)];
        eprintln!("[CI-ASSET-READ] fd={fd} path={name:?} offset={offset:?} requested={size} result={result} sample_len={sample_len} fnv1a={hash:08x} prefix={prefix:02x?}");
    }
    result
}
pub fn lseek(env: &mut Environment, fd: FileDescriptor, offset: off_t, whence: i32) -> off_t {
    let trace = ci_asset_io_enabled();
    let result = ci_asset_seek_impl(env, fd, offset, whence);
    if trace { eprintln!("[CI-ASSET-SEEK] fd={fd} offset={offset} whence={whence} result={result}"); }
    result
}
