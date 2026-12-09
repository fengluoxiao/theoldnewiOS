"""Add bounded file observations to a CI prepared tree, never to device IPAs."""


def instrument(templates, runtime):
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
        eprintln!("[CI-ASSET-STAT] path={name:?} result={result} raw={bytes:02x?}");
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
