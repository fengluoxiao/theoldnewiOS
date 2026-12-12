"""Deliver the main dispatch callback family through the actual guest main loop."""


def apply(root, replace_once):
    # A dispatch queue is an executable scheduling identity, not an opaque
    # source-type tag. Both Mach-O linking paths must use the canonical export.
    dyld=root/'src/dyld.rs'
    source=dyld.read_text(encoding='utf-8')
    for name in ['__dispatch_main_q','__dispatch_queue_main']:
        for variable in ['name','symbol']:
            marker=f'                || {variable} == "{name}"\n'
            assert source.count(marker)==1,marker
            source=source.replace(marker,'')
    dyld.write_text(source,encoding='utf-8',newline='\n')
    path = root / 'src/libc/dispatch.rs'
    replace_once(path,'''pub const CONSTANTS: ConstantExports = &[(
    "__dispatch_main_q",''','''pub const CONSTANTS: ConstantExports = &[
    ("__dispatch_queue_main", HostConstant::Custom(|_| -> ConstVoidPtr {
        MutVoidPtr::from_bits(MAIN_QUEUE_PTR).cast_const()
    })),(
    "__dispatch_main_q",''')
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
