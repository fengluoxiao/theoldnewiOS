"""Submit background async work to guest queue workers instead of reentering callers."""


def apply(root, replace_once):
    path = root / 'src/libc/dispatch.rs'
    replace_once(path, '    named_queues: HashMap<String, u32>,', '''    named_queues: HashMap<String, u32>,
    worker_queues: HashMap<u32, crate::objc::id>,
    concurrent_queues: std::collections::HashSet<u32>,''')
    replace_once(path, '    st.named_queues.insert(label_str, handle);', '''    st.named_queues.insert(label_str, handle);
    if attr != 0 { st.concurrent_queues.insert(handle); }''')
    source = path.read_text(encoding='utf-8')
    for name, body in [
        ('dispatch_async', '    oldnewios_main::block_on(env, queue, block, false);'),
        ('dispatch_async_f', '    oldnewios_main::function_on(env, queue, context, work, false);'),
        ('dispatch_sync', '''    if queue.to_bits() == MAIN_QUEUE_PTR && env.current_thread == 0 {
        if !block.is_null() { with_queue(env, queue, |env| call_void_block(env, block)); }
    } else {
        oldnewios_main::block_on(env, queue, block, true);
    }'''),
        ('dispatch_sync_f', '''    if queue.to_bits() == MAIN_QUEUE_PTR && env.current_thread == 0 {
        if work != GuestFunction::null_ptr() {
            let _: () = with_queue(env, queue, |env| work.call_from_host(env, (context,)));
        }
    } else {
        oldnewios_main::function_on(env, queue, context, work, true);
    }'''),
    ]:
        start = source.index('fn ' + name + '(')
        opening = source.index(' {', start) + 2
        end = source.index('\n}', opening)
        source = source[:opening] + '\n' + body + source[end:]
    source = source.replace('//!   - `dispatch_async` / `dispatch_sync` call the block immediately.',
                            '//!   - async work is copied and submitted to guest queue workers.')
    path.write_text(source, encoding='utf-8', newline='\n')
