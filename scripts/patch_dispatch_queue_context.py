"""Report logical dispatch execution context independently for each guest thread.

This corrects queue identity; it does not substitute a full async scheduler.
"""


def apply(root, replace_once):
    path = root / 'src/libc/dispatch.rs'
    replace_once(path, '    current_queue_stack: Vec<u32>,',
                 '    current_queue_stack: HashMap<crate::environment::ThreadId, Vec<u32>>,')
    replace_once(path, '''fn dispatch_get_current_queue(_env: &mut Environment) -> dispatch_queue_t {
    // We always run on the "main" queue.
    MutVoidPtr::from_bits(MAIN_QUEUE_PTR)
}''', '''fn dispatch_get_current_queue(env: &mut Environment) -> dispatch_queue_t {
    let thread = env.current_thread;
    let current = get_state(env).current_queue_stack.get(&thread)
        .and_then(|stack| stack.last()).copied()
        .unwrap_or(if thread == 0 { MAIN_QUEUE_PTR } else { GLOBAL_QUEUE_PTR });
    MutVoidPtr::from_bits(current)
}

fn with_queue<R>(env: &mut Environment, queue: dispatch_queue_t,
                 work: impl FnOnce(&mut Environment) -> R) -> R {
    let thread = env.current_thread;
    get_state(env).current_queue_stack.entry(thread).or_default().push(queue.to_bits());
    let result = work(env);
    let stack = get_state(env).current_queue_stack.get_mut(&thread).unwrap();
    assert_eq!(stack.pop(), Some(queue.to_bits()));
    if stack.is_empty() { get_state(env).current_queue_stack.remove(&thread); }
    result
}''')
    source = path.read_text(encoding='utf-8')
    before = '''        get_state(env).current_queue_stack.push(queue.to_bits());
        call_void_block(env, block);
        get_state(env).current_queue_stack.pop();'''
    assert source.count(before) == 2
    source = source.replace(before, '        with_queue(env, queue, |env| call_void_block(env, block));')
    # All queue-taking callback families must expose the supplied queue to
    # nested calls. Barrier variants already delegate to async/sync.
    for name in ['dispatch_async_f', 'dispatch_sync_f', 'dispatch_apply', 'dispatch_apply_f',
                 'dispatch_after', 'dispatch_after_f', 'dispatch_group_async',
                 'dispatch_group_async_f', 'dispatch_group_notify', 'dispatch_group_notify_f']:
        start = source.index('fn ' + name + '(')
        end = source.index('\n}', start) + 2
        part = source[start:end]
        assert '_queue: dispatch_queue_t' in part
        part = part.replace('_queue: dispatch_queue_t', 'queue: dispatch_queue_t')
        part = part.replace('        call_void_block(env, block);',
                            '        with_queue(env, queue, |env| call_void_block(env, block));')
        part = part.replace('let _: () = work.call_from_host(env, (context,));',
                            'let _: () = with_queue(env, queue, |env| work.call_from_host(env, (context,)));')
        part = part.replace('let _: () = work.call_from_host(env, (context, i));',
                            'let _: () = with_queue(env, queue, |env| work.call_from_host(env, (context, i)));')
        part = part.replace('let _: () = invoke.call_from_host(env, (block, i));',
                            'let _: () = with_queue(env, queue, |env| invoke.call_from_host(env, (block, i)));')
        source = source[:start] + part + source[end:]
    before = '''    let state = get_state(env);
    let current = state
        .current_queue_stack
        .last()
        .copied()
        .unwrap_or(MAIN_QUEUE_PTR);'''
    assert source.count(before) == 1
    source = source.replace(before, '''    let current = dispatch_get_current_queue(env).to_bits();
    let state = get_state(env);''')
    path.write_text(source, encoding='utf-8', newline='\n')
