"""Preserve ARM32 hidden struct destinations in both Objective-C super ABIs."""


def apply(root, replace_once):
    path = root / 'src/objc/messages.rs'
    for name in ['objc_msgSendSuper2_stret', 'objc_msgSendSuper_stret']:
        start = f'pub(super) fn {name}('
        source = path.read_text(encoding='utf-8')
        a = source.index(start)
        b = source.index('\n}', a) + 2
        before = source[a:b]
        after = before.replace('    env: &mut Environment,\n', '    env: &mut Environment,\n    _stret: MutVoidPtr,\n', 1)
        after = after.replace('write_next_arg(&mut 0,', 'write_next_arg(&mut 1,', 1)
        after = after.replace('// Rewrite first argument to match the normal ABI.',
                              '// Keep the destination in r0; replace objc_super with self in r1.')
        assert before != after and after.count('_stret: MutVoidPtr') == 1
        replace_once(path, before, after)
    source = path.read_text(encoding='utf-8')
    a = source.index('        // Struct returns (stret) for super-calls aren\'t implemented yet.')
    b = source.index('\n    } else {', a)
    source = source[:a] + '''        (objc_msgSendSuper2_stret as fn(&mut Environment, MutVoidPtr, ConstPtr<objc_super>, SEL))
            .call_from_host(env, args)''' + source[b:]
    path.write_text(source, encoding='utf-8', newline='\n')
    path = root / 'src/objc.rs'
    for name in ['objc_msgSendSuper2_stret', 'objc_msgSendSuper_stret']:
        replace_once(path, f'export_c_func!({name}(_, _))', f'export_c_func!({name}(_, _, _))')
