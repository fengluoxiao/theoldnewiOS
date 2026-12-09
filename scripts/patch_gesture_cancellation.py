"""Let a recognized gesture cancel a control before touch-up actions fire."""


def apply(root, replace_once):
    control = root / 'src/frameworks/uikit/ui_view/ui_control.rs'
    replace_once(control, 'const UIControlEventTouchUpOutside: UIControlEvents = 1 << 7;',
                 'const UIControlEventTouchUpOutside: UIControlEvents = 1 << 7;\nconst UIControlEventTouchCancel: UIControlEvents = 1 << 8;')
    replace_once(control, '- (())addTarget:(id)target', '''- (())touchesCancelled:(id)touches withEvent:(id)event {
    let touch: id = msg![env; touches anyObject];
    let tracked = env.objc.borrow::<UIControlHostObject>(this).tracked_touch;
    if tracked == nil || tracked != touch { return; }
    () = msg![env; this cancelTrackingWithEvent:event];
    let host = env.objc.borrow_mut::<UIControlHostObject>(this);
    host.tracking = false;
    host.tracked_touch = nil;
    release(env, tracked);
    () = msg![env; this setHighlighted:false];
    send_actions(env, this, event, UIControlEventTouchCancel);
}

- (())addTarget:(id)target''')
    path = root / 'src/frameworks/uikit/ui_gesture_recognizer.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('pub(super) fn touches_ended(')
    end = source.index('\npub(super) fn touches_cancelled(', start)
    fragment = source[start:end]
    assert fragment.count('        return;') == 2
    fragment = fragment.replace('touches: id) {', 'touches: id) -> bool {', 1)
    fragment = fragment.replace('        return;', '        return false;')
    fragment = fragment.replace('    let recognizers = super::ui_view::gesture_recognizers(env, view);',
                                '    let mut cancel_view = false;\n    let recognizers = super::ui_view::gesture_recognizers(env, view);', 1)
    before = '            send_action(env, recognizer);'
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, '''            cancel_view |= env.objc.borrow::<UIGestureRecognizerHostObject>(recognizer)
                .cancels_touches_in_view;
            send_action(env, recognizer);''')
    assert fragment.rstrip().endswith('    }\n}')
    fragment = fragment.rstrip()[:-1] + '    cancel_view\n}\n'
    path.write_text(source[:start]+fragment+source[end:], encoding='utf-8', newline='\n')
    path = root / 'src/frameworks/uikit/ui_touch.rs'
    replace_once(path, '''        let _: () = msg![env;
            view touchesEnded:v_set withEvent:event];
        super::ui_gesture_recognizer::touches_ended(env, view, v_set);
        touchhle_send_cocos_touch_aliases_to_chain(env, view, "ended", v_set, event);''', '''        let cancelled = super::ui_gesture_recognizer::touches_ended(env, view, v_set);
        if cancelled {
            let array: id = msg![env; v_set allObjects];
            let count: NSUInteger = msg![env; array count];
            for index in 0..count {
                let touch: id = msg![env; array objectAtIndex:index];
                env.objc.borrow_mut::<UITouchHostObject>(touch).phase = UITouchPhaseCancelled;
            }
            () = msg![env; view touchesCancelled:v_set withEvent:event];
            touchhle_send_cocos_touch_aliases_to_chain(env, view, "cancelled", v_set, event);
        } else {
            () = msg![env; view touchesEnded:v_set withEvent:event];
            touchhle_send_cocos_touch_aliases_to_chain(env, view, "ended", v_set, event);
        }''')
