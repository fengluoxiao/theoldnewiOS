/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! A NIB's root controller outlet can precede its controller's view outlet.
//! Do not load/install an incomplete object graph while connections are wired.
use super::*;
use crate::frameworks::uikit::ui_view_controller::UIViewControllerHostObject;
use crate::Environment;

pub(crate) fn begin(env: &mut Environment) {
    env.framework_state.uikit.ui_view.ui_window.nib_depth += 1;
}

pub(crate) fn defer(env: &mut Environment, window: id, controller: id) -> bool {
    let state = &env.framework_state.uikit.ui_view.ui_window;
    if state.nib_depth == 0 {
        return false;
    }
    let previous = state.root_view_controllers.get(&window).copied().unwrap_or(nil);
    if previous != controller {
        if controller != nil {
            retain(env, controller);
            env.framework_state.uikit.ui_view.ui_window.root_view_controllers.insert(window, controller);
        } else {
            env.framework_state.uikit.ui_view.ui_window.root_view_controllers.remove(&window);
        }
        if previous != nil {
            // Inspect the loaded view directly: the view getter could start
            // another load while the current NIB is still incomplete.
            let view = env.objc.borrow::<UIViewControllerHostObject>(previous).view;
            if view != nil {
                let parent: id = msg![env; view superview];
                if parent == window {
                    () = msg![env; view removeFromSuperview];
                }
            }
            release(env, previous);
        }
    }
    if !env.framework_state.uikit.ui_view.ui_window.nib_root_windows.contains(&window) {
        retain(env, window);
        env.framework_state.uikit.ui_view.ui_window.nib_root_windows.push(window);
    }
    true
}

pub(crate) fn finish(env: &mut Environment) {
    let state = &mut env.framework_state.uikit.ui_view.ui_window;
    assert!(state.nib_depth > 0);
    state.nib_depth -= 1;
    if state.nib_depth != 0 {
        return;
    }
    let windows = std::mem::take(&mut state.nib_root_windows);
    for window in windows {
        let controller = env.framework_state.uikit.ui_view.ui_window
            .root_view_controllers.get(&window).copied().unwrap_or(nil);
        if controller != nil {
            retain(env, controller);
            let view: id = msg![env; controller view];
            // loadView/viewDidLoad may reenter and change the window's root.
            let current = env.framework_state.uikit.ui_view.ui_window
                .root_view_controllers.get(&window).copied().unwrap_or(nil);
            if current == controller && view != nil {
                let bounds: CGRect = msg![env; window bounds];
                () = msg![env; view setFrame:bounds];
                () = msg![env; window addSubview:view];
            }
            release(env, controller);
        }
        release(env, window);
    }
}
