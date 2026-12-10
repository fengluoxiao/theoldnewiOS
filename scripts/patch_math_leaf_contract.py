"""Darwin's rounding functions preserve errno; share that pure-call contract."""


def apply(root, replace_once):
    path = root / 'src/libc/math.rs'
    source = path.read_text(encoding='utf-8')
    for name, ty in [('floor', 'f64'), ('ceil', 'f64'), ('round', 'f64'),
                     ('floorf', 'f32'), ('ceilf', 'f32'), ('roundf', 'f32')]:
        before = f'''fn {name}(env: &mut Environment, arg: {ty}) -> {ty} {{
    // TODO: handle errno properly
    set_errno(env, 0);'''
        if source.count(before) != 1:
            raise RuntimeError('Rounding function contract changed: ' + name)
        source = source.replace(before,
            f'fn {name}(_env: &mut Environment, arg: {ty}) -> {ty} {{')
    path.write_text(source, encoding='utf-8', newline='\n')
