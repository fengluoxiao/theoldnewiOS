"""Keep CADisplayLink frame timestamps on the Core Animation monotonic clock."""


def apply(root, replace_once):
    path = root / 'src/frameworks/core_animation/ca_display_link.rs'
    replace_once(path, '    frame_interval: NSInteger,', '''    frame_interval: NSInteger,
    /// One stable media-clock sample per delivered callback, never wall time.
    timestamp: f64,
    target_timestamp: f64,''')
    source = path.read_text(encoding='utf-8')
    start = source.index('// The time value associated with the last displayed frame.')
    end = source.index('// frameInterval:', start)
    source = source[:start] + '''// timestamp and targetTimestamp use the same monotonic epoch as
// CACurrentMediaTime. Repeated reads during one callback are identical.
- (f64)timestamp {
    env.objc.borrow::<CADisplayLinkHostObject>(this).timestamp
}

- (f64)targetTimestamp {
    env.objc.borrow::<CADisplayLinkHostObject>(this).target_timestamp
}

// The legacy guest display model has a 60Hz base. frameInterval changes
// callback cadence, not the duration of one display refresh.
- (f64)duration {
    1.0 / 60.0
}

''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(path, '    // Signature is `- (void) selector:(CADisplayLink *)sender;`', '''    let timestamp = crate::frameworks::core_animation::CACurrentMediaTime(env);
    let host = env.objc.borrow_mut::<CADisplayLinkHostObject>(this);
    host.timestamp = timestamp;
    host.target_timestamp = timestamp + host.frame_interval as f64 / 60.0;
    // Signature is `- (void) selector:(CADisplayLink *)sender;`''')
