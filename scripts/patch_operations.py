"""Connect the ARM32 Blocks runtime and Foundation operation lifecycle."""
def apply(root,replace_once):
    replace_once(root/'src/frameworks/foundation.rs','    ns_thread: ns_thread::State,',
                 '    ns_operation: ns_operation::State,\n    ns_thread: ns_thread::State,')
    replace_once(root/'src/frameworks/foundation/ns_run_loop.rs','''        if is_main_run_loop {
            media_player::handle_players(env);''','''        if is_main_run_loop {
            super::ns_operation::pump(env);
            media_player::handle_players(env);''')
    replace_once(root/'src/libc.rs','    class_exports: &[],','    class_exports: &[blocks::CLASSES],')
    replace_once(root/'src/libc.rs','        ctype::CONSTANTS,','        blocks::CONSTANTS,\n        ctype::CONSTANTS,')
    path=root/'src/dyld.rs';source=path.read_text(encoding='utf-8')
    start=source.index('            } else if name == "__NSConcreteGlobalBlock"')
    end=source.index('            } else if name == "__ZTV',start)
    source=source[:start]+'''            } else if let Some(class_name) = crate::libc::blocks::class_name(name) {
                objc.link_class(class_name, false, mem).cast().cast_const()
'''+source[end:]
    start=source.index('            if symbol == "__NSConcreteStackBlock"')
    end=source.index('\n            // C++ / ObjC exception handling symbols.',start)
    source=source[:start]+'''            if let Some(class_name) = crate::libc::blocks::class_name(symbol) {
                let class = objc.link_class(class_name, false, mem);
                mem.write(ptr_ptr, class.cast().cast_const());
                continue;
            }
'''+source[end:]
    source=source.replace('        let mut block_class_addrs: HashMap<String, u32> = HashMap::new();','')
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(root/'src/objc/classes.rs','''    let _ = env;
    block
}''','''    crate::libc::blocks::copy(env, block.cast_const().cast()).cast_mut().cast()
}''')
