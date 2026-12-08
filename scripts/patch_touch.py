"""Apply general UIKit touch lifecycle fixes to the pinned engine."""


def apply(destination, replace_once):
    import re
    touch = destination / 'src/frameworks/uikit/ui_touch.rs'
    with touch.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\nmod oldnewios_input;\n')
    replace_once(touch,
        'pub const UITouchPhaseEnded: UITouchPhase = 3;',
        'pub const UITouchPhaseEnded: UITouchPhase = 3;\n'
        'pub const UITouchPhaseCancelled: UITouchPhase = 4;')
    replace_once(touch,
        '        Event::TouchesUp(map) => handle_touches_up(env, map),',
        '        Event::TouchesUp(map) => handle_touches_up(env, map),\n'
        '        Event::TouchCancelled(finger) => oldnewios_input::cancel(env, &[finger]),')
    replace_once(touch,
        '    result\n}\n\n- (CGPoint)previousLocationInView:',
        '    oldnewios_input::trace_location(env, this, that_view, result);\n'
        '    result\n}\n\n- (CGPoint)previousLocationInView:')
    replace_once(touch,
        '            return handle_touches_move(env, HashMap::from([(finger_id, coords)]));',
        '            // A duplicate must not abandon other fingers in the batch.\n'
        '            continue;')
    # Temporary event sets own their touches and indirectly retain views. They
    # must be released with the callback pool, rather than surviving every move.
    source = touch.read_text(encoding='utf-8')
    pattern = r'    let (touches|all_touches_set): id = msg_class!\[env;\s*NSMutableSet\s*allocWithZone:\(MutVoidPtr::null\(\)\)\];'
    source, count = re.subn(pattern, lambda match: match.group(0) + '\n    autorelease(env, ' + match.group(1) + ');', source)
    if count != 5 or source.count('            e.insert(s);') != 3:
        raise RuntimeError('Unexpected temporary touch set layout')
    source = source.replace('            e.insert(s);', '            autorelease(env, s);\n            e.insert(s);')
    touch.write_text(source, encoding='utf-8', newline='\n')
    source = touch.read_text(encoding='utf-8')
    start = source.index('            let stuck: Vec<FingerId> = env')
    end = source.index('\n        if let Entry::Vacant(e) = view_touches.entry(view)', start)
    replace_once(touch, source[start:end],
        '            // UIKit keeps the first finger in a single-touch view.\n'
        '            // Ignore the additional finger without replacing the first.\n'
        '            () = msg![env; all_touches_set removeObject:touch];\n'
        '            let finger = finger_id_for_touch(env, touch);\n'
        '            if let Some(t) = env.framework_state.uikit.ui_touch.current_touches.remove(&finger) {\n'
        '                release(env, t);\n'
        '            }\n'
        '            continue;\n'
        '        }\n')
    # Remove all class-name guesses from touch admission: the app's property
    # controls whether its view receives multiple fingers.
    replace_once(touch,
        '        if !is_multi_touch_enabled && !touchhle_cocos_should_allow_multitouch(env, view)\n',
        '        if !is_multi_touch_enabled\n')
    source = touch.read_text(encoding='utf-8')
    start = source.index('fn touchhle_cocos_should_allow_multitouch(')
    end = source.index('\npub const CLASSES:', start)
    replace_once(touch, source[start:end], '')
    with touch.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('''
fn finger_id_for_touch(env: &Environment, touch: id) -> FingerId {
    *env.framework_state.uikit.ui_touch.current_touches.iter()
        .find(|(_, &candidate)| candidate == touch).unwrap().0
}
''')
    responder = destination / 'src/frameworks/uikit/ui_responder.rs'
    replace_once(responder, '- (id)nextResponder {', '''- (())touchesCancelled:(id)touches withEvent:(id)event {
    let next: id = msg![env; this nextResponder];
    if next != nil { () = msg![env; next touchesCancelled:touches withEvent:event]; }
}

- (id)nextResponder {''')
    recognizers = destination / 'src/frameworks/uikit/ui_gesture_recognizer.rs'
    replace_once(recognizers,
        'pub const UIGestureRecognizerStateFailed: UIGestureRecognizerState = 5;',
        'pub const UIGestureRecognizerStateFailed: UIGestureRecognizerState = 5;\n'
        'pub const UIGestureRecognizerStateCancelled: UIGestureRecognizerState = 4;')
    with recognizers.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('''
pub(super) fn touches_cancelled(env: &mut Environment, view: id) {
    for recognizer in super::ui_view::gesture_recognizers(env, view) {
        let host = env.objc.borrow_mut::<UIGestureRecognizerHostObject>(recognizer);
        host.tracking = false;
        host.state = UIGestureRecognizerStateCancelled;
    }
}
''')
    window = destination / 'src/window.rs'
    replace_once(window, '    TouchesUp(HashMap<FingerId, Coords>),',
        '    TouchesUp(HashMap<FingerId, Coords>),\n    TouchCancelled(FingerId),')
    replace_once(window, '                E::FingerUp {\n                    timestamp,',
        '                E::User { code: 0x4f4e5443, data1, .. } => {\n'
        '                    Event::TouchCancelled(FingerId::Touch(data1 as isize as i64))\n'
        '                }\n'
        '                E::FingerUp {\n                    timestamp,')
    uikit = destination / 'src/frameworks/uikit.rs'
    replace_once(uikit,
        'Event::TouchesDown(..) | Event::TouchesMove(..) | Event::TouchesUp(..) => {',
        'Event::TouchesDown(..) | Event::TouchesMove(..) | Event::TouchesUp(..) | Event::TouchCancelled(..) => {')
    # SDL2 has no finger-cancel event: queue a private marker before SDL's
    # ordinary up cleanup. The subsequent up sees no active guest touch.
    native = destination / 'vendor/rust-sdl2/sdl2-sys/SDL/src/video/uikit/SDL_uikitview.m'
    replace_once(native,
        '- (void)touchesCancelled:(NSSet *)touches withEvent:(UIEvent *)event\n{\n    [self touchesEnded:touches withEvent:event];\n}',
        '''// OldNewiOS: preserve cancellation instead of reporting a normal release.
- (void)touchesCancelled:(NSSet *)touches withEvent:(UIEvent *)event
{
    for (UITouch *touch in touches) {
        SDL_Event cancelled;
        SDL_zero(cancelled);
        cancelled.type = SDL_USEREVENT;
        cancelled.user.code = 0x4f4e5443;
        cancelled.user.data1 = (__bridge void *)touch;
        SDL_PushEvent(&cancelled);
    }
    [self touchesEnded:touches withEvent:event];
}''')
