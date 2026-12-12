"""Deliver signalled CFRunLoop sources instead of silently retaining them."""


def apply(root, replace_once):
    path = root / 'src/frameworks/core_foundation/cf_run_loop.rs'
    source = path.read_text(encoding='utf-8')
    replacements = {
        'CFRunLoopContainsSource': '''    oldnewios_sources::contains(env, rl, source, mode)''',
        'CFRunLoopAddSource': '''    oldnewios_sources::add(env, rl, source, mode);''',
        'CFRunLoopRemoveSource': '''    oldnewios_sources::remove(env, rl, source, mode);''',
        'CFRunLoopSourceInvalidate': '''    oldnewios_sources::invalidate(env, source);''',
    }
    for function, body in replacements.items():
        start = source.index('fn ' + function + '(')
        opening = source.index(' {', start) + 2
        end = source.index('\n}', opening)
        signature = source[start:opening]
        if function == 'CFRunLoopContainsSource':
            for name in ['env', 'rl', 'source', 'mode']:
                signature = signature.replace('_' + name + ':', name + ':')
        source = source[:start] + signature + '\n' + body + source[end:]
    source = source.replace('    pub signaled: bool,',
                            '    pub signaled: bool,\n    pub registrations: Vec<(CFRunLoopRef, CFRunLoopMode)>,')
    source = source.replace('        signaled: false,', '        signaled: false,\n        registrations: Vec::new(),')
    source = source.replace('        let _: MutVoidPtr = retain_cb.call_from_host(env, (info,));',
                            '        let retained: MutVoidPtr = retain_cb.call_from_host(env, (info,));\n'
                            '        env.objc.borrow_mut::<CFRunLoopSourceHostObject>(source).info = retained;')
    source += '\npub(crate) mod oldnewios_sources;\n'
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(root / 'src/frameworks/foundation/ns_run_loop.rs',
                 '        // TODO: We currently don\'t properly handle if an audio queue or audio',
                 '        crate::frameworks::core_foundation::cf_run_loop::oldnewios_sources::service(env, run_loop);\n\n'
                 '        // TODO: We currently don\'t properly handle if an audio queue or audio')
