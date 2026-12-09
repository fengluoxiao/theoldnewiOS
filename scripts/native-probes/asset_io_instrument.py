"""Add bounded file observations to a CI prepared tree, never to device IPAs."""


def instrument(templates, runtime):
    # Foundation NSData reads use Fs::read directly, outside POSIX open/read.
    # Observe that path as well, including failures, without changing the data.
    path = runtime / 'src/fs.rs'
    source = path.read_text(encoding='utf-8')
    before = '    pub fn read<P: AsRef<GuestPath>>(&self, path: P) -> Result<Vec<u8>, ()> {'
    assert source.count(before) == 1
    source = source.replace(before, '''    pub fn read<P: AsRef<GuestPath>>(&self, path: P) -> Result<Vec<u8>, ()> {
        use std::sync::{LazyLock, atomic::{AtomicU32, Ordering}};
        static ENABLED: LazyLock<bool> = LazyLock::new(|| std::env::var_os("OLDNEWIOS_ASSET_IO_TRACE").is_some());
        static COUNT: AtomicU32 = AtomicU32::new(0);
        let result = self.ci_asset_fs_read_impl(path.as_ref());
        if *ENABLED && COUNT.fetch_add(1, Ordering::Relaxed) < 4096 {
            let bytes = result.as_ref().map(Vec::as_slice).unwrap_or(&[]);
            let hash = bytes.iter().fold(2166136261u32, |hash, byte| (hash ^ u32::from(*byte)).wrapping_mul(16777619));
            eprintln!("[CI-ASSET-FS-READ] path={:?} ok={} length={} fnv1a={hash:08x} prefix={:02x?}",path.as_ref(),result.is_ok(),bytes.len(),&bytes[..bytes.len().min(32)]);
        }
        result
    }
    fn ci_asset_fs_read_impl<P: AsRef<GuestPath>>(&self, path: P) -> Result<Vec<u8>, ()> {''')
    path.write_text(source, encoding='utf-8', newline='\n')
    path = runtime / 'src/libc/posix_io.rs'
    source = path.read_text(encoding="utf-8")
    for before, after in [
        ('pub fn open_direct(', 'fn ci_asset_open_impl('),
        ('pub fn read(', 'fn ci_asset_read_impl('),
        ('pub fn lseek(', 'fn ci_asset_seek_impl('),
    ]:
        assert source.count(before) == 1, before
        source = source.replace(before, after)
    path.write_text(source + '\n' + (templates / 'asset_io_probe.rs').read_text(encoding='utf-8'), encoding='utf-8', newline='\n')

    # File-attribute and existence probes can fail before Unity ever opens a
    # resource. Observe original results and bytes without changing either.
    path = runtime / 'src/libc/posix_io/stat.rs'
    source = path.read_text(encoding="utf-8")
    for name in ['stat', 'fstat']:
        before = 'fn '+name+'('
        assert source.count(before) == 1
        source = source.replace(before, 'fn ci_asset_'+name+'_impl(')
    source += '''
fn stat(env: &mut Environment, path: ConstPtr<u8>, buf: MutPtr<stat>) -> i32 {
    let trace = super::ci_asset_io_enabled();
    let name = if trace && !path.is_null() { env.mem.cstr_at_utf8(path).ok().map(str::to_owned) } else { None };
    let result = ci_asset_stat_impl(env, path, buf);
    if trace {
        let bytes = if result == 0 { env.mem.get_bytes_fallible(buf.cast_const().cast(), std::mem::size_of::<stat>() as u32) } else { None };
        eprintln!("[CI-ASSET-STAT] path={name:?} result={result} lr={:#x} raw={bytes:02x?}",env.cpu.regs()[14]);
        static STACKS:std::sync::atomic::AtomicU32=std::sync::atomic::AtomicU32::new(0);
        if STACKS.fetch_add(1,std::sync::atomic::Ordering::Relaxed)<24 {env.stack_trace_current();}
    }
    result
}
fn fstat(env: &mut Environment, fd: FileDescriptor, buf: MutPtr<stat>) -> i32 {
    let trace = super::ci_asset_io_enabled();
    let result = ci_asset_fstat_impl(env, fd, buf);
    if trace {
        let bytes = if result == 0 { env.mem.get_bytes_fallible(buf.cast_const().cast(), std::mem::size_of::<stat>() as u32) } else { None };
        eprintln!("[CI-ASSET-FSTAT] fd={fd} result={result} raw={bytes:02x?}");
    }
    result
}
'''
    path.write_text(source, encoding="utf-8", newline="\n")
    path = runtime / 'src/libc/unistd.rs'
    source = path.read_text(encoding="utf-8")
    before = 'fn access('
    assert source.count(before) == 1
    source = source.replace(before, 'fn ci_asset_access_impl(')
    source += '''
fn access(env: &mut Environment, path: ConstPtr<u8>, mode: i32) -> i32 {
    let trace = crate::libc::posix_io::ci_asset_io_enabled();
    let name = if trace && !path.is_null() { env.mem.cstr_at_utf8(path).ok().map(str::to_owned) } else { None };
    let result = ci_asset_access_impl(env, path, mode);
    if trace { eprintln!("[CI-ASSET-ACCESS] path={name:?} mode={mode} result={result}"); }
    result
}
'''
    path.write_text(source, encoding="utf-8", newline="\n")
