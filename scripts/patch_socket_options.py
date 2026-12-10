"""Handle legal Darwin socket queries without asserting on application input."""


def apply(root, replace_once):
    path = root / 'src/libc/sys/socket.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('fn getsockopt(')
    end = source.index('\nfn setsockopt(', start)
    source = source[:start] + '''fn getsockopt(
    env: &mut Environment, socket: i32, level: i32, option_name: i32,
    option_value: MutVoidPtr, option_len: MutPtr<socklen_t>,
) -> i32 {
    oldnewios_options::get(env, socket, level, option_name, option_value, option_len)
}
''' + source[end:]
    source += '\nmod oldnewios_options;\n'
    path.write_text(source, encoding='utf-8', newline='\n')
