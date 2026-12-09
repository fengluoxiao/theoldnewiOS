"""Deliver the main dispatch callback family through the actual guest main loop."""


def apply(root, replace_once):
    path = root / 'src/libc/dispatch.rs'
    source = path.read_text(encoding='utf-8')
    for name, function, synchronous in [('dispatch_async', False, False),
                                        ('dispatch_sync', False, True),
                                        ('dispatch_async_f', True, False),
                                        ('dispatch_sync_f', True, True)]:
        start = source.index('fn ' + name + '(')
        opening = source.index(' {', start) + 2
        condition = 'queue.to_bits() == MAIN_QUEUE_PTR'
        if synchronous:
            condition += ' && env.current_thread != 0'
        call = ('oldnewios_main::function(env, context, work, ' if function
                else 'oldnewios_main::block(env, block, ')
        call += ('true' if synchronous else 'false') + ');'
        source = source[:opening] + '\n    if ' + condition + ' {\n        ' + call + '\n        return;\n    }' + source[opening:]
    source += '\npub(crate) mod oldnewios_main;\n'
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(root / 'src/libc.rs', 'class_exports: &[blocks::CLASSES],',
                 'class_exports: &[blocks::CLASSES, dispatch::oldnewios_main::CLASSES],')
