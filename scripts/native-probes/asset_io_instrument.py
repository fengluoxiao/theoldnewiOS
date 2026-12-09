"""Add bounded file observations to a CI prepared tree, never to device IPAs."""


def instrument(templates, runtime):
    path = runtime / 'src/libc/posix_io.rs'
    source = path.read_text()
    for before, after in [
        ('pub fn open_direct(', 'fn ci_asset_open_impl('),
        ('pub fn read(', 'fn ci_asset_read_impl('),
        ('pub fn lseek(', 'fn ci_asset_seek_impl('),
    ]:
        assert source.count(before) == 1, before
        source = source.replace(before, after)
    path.write_text(source + '\n' + (templates / 'asset_io_probe.rs').read_text())
