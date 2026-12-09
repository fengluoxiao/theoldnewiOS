"""Consume presentation work inside, rather than after, the frame budget."""


def apply(root, replace_once):
    path = root / 'src/frameworks/opengles/eagl.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('- (bool)presentRenderbuffer:')
    end = source.index('\n@end', start)
    part = source[start:end]
    before = '    let sleep_for = limit_framerate(&mut env.objc.borrow_mut::<EAGLContextHostObject>(this).next_frame_due, &env.options);'
    assert part.count(before) == 1
    part = part.replace(before, before.replace('let sleep_for =', 'let frame_deadline =').replace(';', '.map(|delay| Instant::now() + delay);'))
    before = 'if let Some(sleep_for) = sleep_for {\n'
    assert part.count(before) >= 3
    part = part.replace(before, 'if let Some(deadline) = frame_deadline {\n')
    part = part.replace('env.sleep(sleep_for);', 'let remaining = deadline.saturating_duration_since(Instant::now());\n                if !remaining.is_zero() { env.sleep(remaining); }')
    assert 'env.sleep(sleep_for)' not in part
    source = source[:start] + part + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
