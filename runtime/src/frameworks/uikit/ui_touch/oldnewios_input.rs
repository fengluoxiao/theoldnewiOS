/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Preserve per-finger cancellation through SDL2 and the guest UIKit ABI.
use super::*;

pub(super) fn trace_location(env: &Environment, touch: id, view: id, point: CGPoint) {
    use std::sync::{
        atomic::{AtomicU32, Ordering},
        LazyLock,
    };
    static ENABLED: LazyLock<bool> =
        LazyLock::new(|| std::env::var_os("OLDNEWIOS_TRACE_VIEWS").is_some());
    static COUNT: AtomicU32 = AtomicU32::new(0);
    if !*ENABLED || COUNT.fetch_add(1, Ordering::Relaxed) >= 128 {
        return;
    }
    let phase = env.objc.borrow::<UITouchHostObject>(touch).phase;
    log!(
        "[TOUCH-LOCATION] touch={touch:?} view={view:?} phase={phase} x={} y={}",
        point.x,
        point.y
    );
}

pub(super) fn cancel(env: &mut Environment, fingers: &[FingerId]) {
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let all: id = msg_class![env; NSMutableSet new];
    autorelease(env, all);
    let active: Vec<_> = env
        .framework_state
        .uikit
        .ui_touch
        .current_touches
        .values()
        .copied()
        .collect();
    for touch in active {
        () = msg![env; all addObject:touch];
    }
    let timestamp: NSTimeInterval = {
        let process: id = msg_class![env; NSProcessInfo processInfo];
        msg![env; process systemUptime]
    };
    let mut by_view = HashMap::new();
    for finger in fingers {
        let Some(&touch) = env
            .framework_state
            .uikit
            .ui_touch
            .current_touches
            .get(finger)
        else {
            continue;
        };
        let host = env.objc.borrow_mut::<UITouchHostObject>(touch);
        host.phase = UITouchPhaseCancelled;
        host.timestamp = timestamp;
        let view = host.view;
        if view == nil {
            continue;
        }
        let set = *by_view.entry(view).or_insert_with(|| {
            let set: id = msg_class![env; NSMutableSet new];
            autorelease(env, set);
            set
        });
        () = msg![env; set addObject:touch];
    }
    let event = ui_event::new_event(env, all);
    autorelease(env, event);
    for (view, set) in by_view {
        () = msg![env; view touchesCancelled:set withEvent:event];
        super::super::ui_gesture_recognizer::touches_cancelled(env, view);
        touchhle_send_cocos_touch_aliases_to_chain(env, view, "cancelled", set, event);
    }
    for finger in fingers {
        if let Some(touch) = env
            .framework_state
            .uikit
            .ui_touch
            .current_touches
            .remove(finger)
        {
            release(env, touch);
        }
    }
    release(env, pool);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::frameworks::core_graphics::CGSize;

    #[test]
    fn oldnewios_multitouch_lifecycle() {
        let mut env = Environment::new_without_app(
            Default::default(),
            crate::image::Image::from_pixel_vec(vec![255; 4], (1, 1)),
        )
        .unwrap();
        let pool: id = msg_class![&mut env; NSAutoreleasePool new];
        let rect = CGRect {
            origin: CGPoint { x: 0.0, y: 0.0 },
            size: CGSize {
                width: 320.0,
                height: 480.0,
            },
        };
        let window: id = msg_class![&mut env; UIWindow alloc];
        let window: id = msg![&mut env; window initWithFrame:rect];
        () = msg![&mut env; window setHidden:false];
        let view: id = msg_class![&mut env; UIView alloc];
        let view: id = msg![&mut env; view initWithFrame:rect];
        () = msg![&mut env; window addSubview:view];
        () = msg![&mut env; view setMultipleTouchEnabled:true];
        let a = FingerId::Touch(101);
        let b = FingerId::Touch(202);
        handle_event(
            &mut env,
            Event::TouchesDown(HashMap::from([(a, (60.0, 100.0)), (b, (240.0, 100.0))])),
        );
        let ids = env.framework_state.uikit.ui_touch.current_touches.clone();
        assert_eq!(ids.len(), 2);
        assert_ne!(ids[&a], ids[&b]);
        handle_event(
            &mut env,
            Event::TouchesMove(HashMap::from([(a, (50.0, 110.0))])),
        );
        assert_eq!(env.framework_state.uikit.ui_touch.current_touches, ids);
        let first = env.objc.borrow::<UITouchHostObject>(ids[&a]);
        assert_eq!(first.view, view);
        assert_eq!(first.location, CGPoint { x: 50.0, y: 110.0 });
        assert_eq!(first.previous_location, CGPoint { x: 60.0, y: 100.0 });
        assert_eq!(first.phase, UITouchPhaseMoved);
        assert_eq!(
            env.objc.borrow::<UITouchHostObject>(ids[&b]).phase,
            UITouchPhaseStationary
        );
        // Keep a reference to inspect the cancelled object's final phase.
        retain(&mut env, ids[&a]);
        handle_event(&mut env, Event::TouchCancelled(a));
        assert_eq!(
            env.objc.borrow::<UITouchHostObject>(ids[&a]).phase,
            UITouchPhaseCancelled
        );
        assert_eq!(env.framework_state.uikit.ui_touch.current_touches.len(), 1);
        assert_eq!(
            env.framework_state.uikit.ui_touch.current_touches[&b],
            ids[&b]
        );
        // SDL's cleanup up must not end a second finger or resurrect the first.
        handle_event(
            &mut env,
            Event::TouchesUp(HashMap::from([(a, (50.0, 110.0))])),
        );
        assert_eq!(env.framework_state.uikit.ui_touch.current_touches.len(), 1);
        handle_event(
            &mut env,
            Event::TouchesUp(HashMap::from([(b, (240.0, 100.0))])),
        );
        assert!(env
            .framework_state
            .uikit
            .ui_touch
            .current_touches
            .is_empty());
        () = msg![&mut env; view setMultipleTouchEnabled:false];
        handle_event(
            &mut env,
            Event::TouchesDown(HashMap::from([(a, (60.0, 100.0))])),
        );
        let first = env.framework_state.uikit.ui_touch.current_touches[&a];
        handle_event(
            &mut env,
            Event::TouchesDown(HashMap::from([(b, (240.0, 100.0))])),
        );
        assert_eq!(env.framework_state.uikit.ui_touch.current_touches.len(), 1);
        assert_eq!(
            env.framework_state.uikit.ui_touch.current_touches[&a],
            first
        );
        handle_event(
            &mut env,
            Event::TouchesUp(HashMap::from([(a, (60.0, 100.0))])),
        );
        release(&mut env, ids[&a]);
        release(&mut env, view);
        release(&mut env, window);
        release(&mut env, pool);
    }
}
