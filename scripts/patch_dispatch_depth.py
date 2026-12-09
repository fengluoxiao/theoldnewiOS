"""Keep the existing recursion limit per guest coroutine, not per host thread."""


def apply(root, replace_once):
    path = root/'src/objc.rs'
    replace_once(path, 'mod messages;', 'mod messages;\nmod dispatch_depth;')
    replace_once(path, 'pub struct ObjC {',
        'pub struct ObjC {\n    dispatch_depths: std::rc::Rc<dispatch_depth::DispatchDepths>,')
    replace_once(path, '        ObjC {\n            selectors:',
        '        ObjC {\n            dispatch_depths: Default::default(),\n            selectors:')
    path = root/'src/objc/messages.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('    // Host-side recursion guard.')
    end = source.index('    if depth > MAX_DEPTH {', start)
    source = source[:start] + '''    // Guest threads have separate coroutine stacks on the same host thread.
    // A suspended dispatch must not consume another guest thread's limit.
    // The guard owns its counter so yielding/moving Environment is safe.
    const MAX_DEPTH: usize = 256;
    let _guard = env.objc.dispatch_depths.enter(env.current_thread);
    let depth = _guard.depth();
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
