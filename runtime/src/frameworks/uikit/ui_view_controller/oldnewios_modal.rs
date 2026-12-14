/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Deferred presentation shared by all guest view controllers.
use super::*;
use crate::libc::blocks;

fn take_completion(env: &mut Environment, controller: id) -> id {
    let h = env
        .objc
        .borrow_mut::<UIViewControllerHostObject>(controller);
    std::mem::replace(&mut h.presentation_completion, nil)
}

pub(super) fn present(
    env: &mut Environment,
    controller: id,
    modal: id,
    animated: bool,
    completion: id,
) {
    if modal == nil || modal == controller {
        return;
    }
    // A stack block may outlive the call while waiting for a window.
    let block = blocks::copy(env, completion.cast_const().cast());
    retain(env, controller);
    retain(env, modal);
    () = msg![env; controller presentModalViewController:modal animated:animated];
    let h = env.objc.borrow::<UIViewControllerHostObject>(controller);
    let view = env.objc.borrow::<UIViewControllerHostObject>(modal).view;
    if h.presented_view_controller == modal && h.presentation_pending.is_some() {
        let previous = take_completion(env, controller);
        env.objc
            .borrow_mut::<UIViewControllerHostObject>(controller)
            .presentation_completion = block.cast_mut().cast();
        blocks::release_block(env, previous.cast_const().cast());
    } else {
        if h.presented_view_controller == modal && view != nil {
            let window: id = msg![env; view window];
            if window != nil {
                blocks::invoke(env, block.cast_mut().cast());
            }
        }
        blocks::release_block(env, block);
    }
    release(env, modal);
    release(env, controller);
}

pub(super) fn dismiss(env: &mut Environment, controller: id, animated: bool, completion: id) {
    // A child can dismiss a modal navigation controller it is embedded in.
    let mut owner = controller;
    loop {
        let h = env.objc.borrow::<UIViewControllerHostObject>(owner);
        if h.presented_view_controller != nil || h.presenting_view_controller != nil {
            break;
        }
        let parent: id = msg![env; owner parentViewController];
        if parent == nil || parent == owner {
            return;
        }
        owner = parent;
    }
    let block = blocks::copy(env, completion.cast_const().cast());
    retain(env, owner);
    () = msg![env; owner dismissModalViewControllerAnimated:animated];
    blocks::invoke(env, block.cast_mut().cast());
    blocks::release_block(env, block);
    release(env, owner);
}

#[derive(Default)]
pub(crate) struct State {
    // Weak until a traversal starts; controller deallocation cancels its entry.
    controllers: Vec<id>,
    flushing: bool,
}
pub(crate) fn enqueue(env: &mut Environment, controller: id, animated: bool) {
    env.objc
        .borrow_mut::<UIViewControllerHostObject>(controller)
        .presentation_pending = Some(animated);
    let pending = &mut env.framework_state.uikit.pending_modal.controllers;
    if !pending.contains(&controller) {
        pending.push(controller);
    }
}
pub(crate) fn forget(env: &mut Environment, controller: id) {
    env.framework_state
        .uikit
        .pending_modal
        .controllers
        .retain(|&value| value != controller);
    env.objc
        .borrow_mut::<UIViewControllerHostObject>(controller)
        .presentation_pending = None;
    let block = take_completion(env, controller);
    blocks::release_block(env, block.cast_const().cast());
}
pub(crate) fn flush(env: &mut Environment) {
    let state = &env.framework_state.uikit.pending_modal;
    if state.flushing || state.controllers.is_empty() {
        return;
    }
    let windows = env.framework_state.uikit.ui_view.ui_window.windows.clone();
    if !windows
        .into_iter()
        .any(|window| !msg![env; window isHidden])
    {
        return;
    }
    env.framework_state.uikit.pending_modal.flushing = true;
    let controllers = std::mem::take(&mut env.framework_state.uikit.pending_modal.controllers);
    // One callback may destroy a sibling controller. Retain the entire snapshot
    // before the first callback, then balance it within this traversal.
    for &controller in &controllers {
        retain(env, controller);
    }
    for controller in controllers {
        let host = env.objc.borrow::<UIViewControllerHostObject>(controller);
        let (pending, modal) = (host.presentation_pending, host.presented_view_controller);
        if let Some(animated) = pending {
            if modal != nil {
                let block = take_completion(env, controller);
                present(env, controller, modal, animated, block);
                blocks::release_block(env, block.cast_const().cast());
            } else {
                forget(env, controller);
            }
        }
        release(env, controller);
    }
    env.framework_state.uikit.pending_modal.flushing = false;
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::frameworks::core_graphics::{CGPoint, CGSize};
    #[test]
    fn oldnewios_modal_before_window_visibility_is_presented_and_cancellation_is_final() {
        let mut env = Environment::new_without_app(
            Default::default(),
            crate::image::Image::from_pixel_vec(vec![255; 4], (1, 1)),
        )
        .unwrap();
        let env = &mut env;
        let pool: id = msg_class![env; NSAutoreleasePool new];
        let _application: id = msg_class![env; UIApplication new];
        let presenter: id = msg_class![env; UIViewController new];
        let modal: id = msg_class![env; UIViewController new];
        let bounds = CGRect {
            origin: CGPoint { x: 0.0, y: 0.0 },
            size: CGSize {
                width: 320.0,
                height: 480.0,
            },
        };
        // This test has no application bundle/nib. Supply ordinary views so
        // it tests the presentation lifecycle without fake resource lookup.
        for controller in [presenter, modal] {
            let view: id = msg_class![env; UIView alloc];
            let view: id = msg![env; view initWithFrame:bounds];
            () = msg![env; controller setView:view];
            release(env, view);
        }
        () = msg![env; presenter presentModalViewController:modal animated:false];
        let view: id = msg![env; modal view];
        let before: id = msg![env; view window];
        assert_eq!(before, nil);
        let references = env.objc.get_refcount(presenter);
        let window: id = msg_class![env; UIWindow alloc];
        let window: id = msg![env; window initWithFrame:bounds];
        () = msg![env; window makeKeyAndVisible];
        crate::frameworks::uikit::ui_view::oldnewios_layout::flush(env);
        let actual: id = msg![env; view window];
        assert_eq!(actual, window);
        assert_eq!(env.objc.get_refcount(presenter), references);
        assert!(env
            .framework_state
            .uikit
            .pending_modal
            .controllers
            .is_empty());
        () = msg![env; presenter dismissModalViewControllerAnimated:false];
        () = msg![env; window setHidden:true];
        env.framework_state.uikit.ui_view.ui_window.key_window = None;
        () = msg![env; presenter presentModalViewController:modal animated:false];
        () = msg![env; presenter dismissModalViewControllerAnimated:false];
        () = msg![env; window makeKeyAndVisible];
        crate::frameworks::uikit::ui_view::oldnewios_layout::flush(env);
        let actual: id = msg![env; view window];
        assert_eq!(actual, nil, "canceled requests must not reappear");
        release(env, modal);
        release(env, presenter);
        release(env, window);
        release(env, pool);
    }
}
