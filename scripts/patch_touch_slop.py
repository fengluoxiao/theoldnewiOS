"""Keep tap qualification tied to the entire touch path, not its endpoint."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_touch.rs'
    replace_once(path, '    start_location: CGPoint,',
                 '    start_location: CGPoint,\n    tap_disqualified: bool,')
    replace_once(path, '        start_location: CGPoint { x: 0.0, y: 0.0 },',
                 '        start_location: CGPoint { x: 0.0, y: 0.0 },\n        tap_disqualified: false,')
    replace_once(path, '            start_location: location,',
                 '            start_location: location,\n            tap_disqualified: false,')
    replace_once(path, '- (NSUInteger)tapCount {\n    1\n}', '''- (NSUInteger)tapCount {
    if env.objc.borrow::<UITouchHostObject>(this).tap_disqualified { 0 } else { 1 }
}''')
    # Movement may be reported only in the final up batch. Check both paths;
    # once a touch leaves the tap radius, returning to its origin is not a tap.
    source = path.read_text(encoding='utf-8')
    before = 'host.location = location;'
    assert source.count(before) == 2
    source = source.replace(before, before + '''
        let dx = location.x - host.start_location.x;
        let dy = location.y - host.start_location.y;
        host.tap_disqualified |= dx * dx + dy * dy > 100.0;''')
    path.write_text(source, encoding='utf-8', newline='\n')
    # Cancellation is implemented in the overlay child module.
    path = root / 'src/frameworks/uikit/ui_touch/oldnewios_input.rs'
    replace_once(path, '        host.phase = UITouchPhaseCancelled;',
                 '        host.phase = UITouchPhaseCancelled;\n        host.tap_disqualified = true;')
    path = root / 'src/frameworks/uikit/ui_gesture_recognizer.rs'
    replace_once(path, '''            env.objc
                .borrow_mut::<UIGestureRecognizerHostObject>(recognizer)
                .current_location = location;''', '''            let host = env.objc.borrow_mut::<UIGestureRecognizerHostObject>(recognizer);
            host.current_location = location;
            let dx = location.x - host.initial_location.x;
            let dy = location.y - host.initial_location.y;
            if host.kind == GestureKind::Tap && dx * dx + dy * dy > 100.0 {
                host.tracking = false;
                host.state = UIGestureRecognizerStateFailed;
            }''')
    # UIKit recognizers on an ancestor also observe touches in its descendants.
    path = root / 'src/frameworks/uikit/ui_view.rs'
    before = '''pub(super) fn gesture_recognizers(env: &Environment, view: id) -> Vec<id> {
    env.objc
        .borrow::<UIViewHostObject>(view)
        .gesture_recognizers
        .clone()
}'''
    replace_once(path, before, '''pub(super) fn gesture_recognizers(env: &Environment, mut view: id) -> Vec<id> {
    let mut result = Vec::new();
    while view != nil {
        let host = env.objc.borrow::<UIViewHostObject>(view);
        result.extend_from_slice(&host.gesture_recognizers);
        view = host.superview;
    }
    result
}''')
