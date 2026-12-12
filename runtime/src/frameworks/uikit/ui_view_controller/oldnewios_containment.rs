/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! UIKit containment ownership and balanced manual appearance transitions.
use super::*;
use crate::frameworks::foundation::ns_array;

#[derive(Default)]
pub(super) struct State {
    children: Vec<id>,
    frames: Vec<Transition>,
    serial: u64,
    target: Option<(bool, bool)>,
}
struct Transition {
    serial: u64,
    forwarded: Vec<id>,
}
pub(super) fn children(env: &mut Environment, this: id) -> id {
    let children = env
        .objc
        .borrow::<UIViewControllerHostObject>(this)
        .containment
        .children
        .clone();
    for &child in &children {
        retain(env, child);
    }
    let array = ns_array::from_vec(env, children);
    autorelease(env, array)
}
pub(super) fn add(env: &mut Environment, this: id, child: id) {
    assert_ne!(child, nil, "A child view controller must not be nil");
    let mut ancestor = this;
    while ancestor != nil {
        assert_ne!(
            ancestor, child,
            "View controller containment must not form a cycle"
        );
        ancestor = env
            .objc
            .borrow::<UIViewControllerHostObject>(ancestor)
            .parent_view_controller;
    }
    if env
        .objc
        .borrow::<UIViewControllerHostObject>(this)
        .containment
        .children
        .contains(&child)
    {
        return;
    }
    retain(env, child);
    let previous = env
        .objc
        .borrow::<UIViewControllerHostObject>(child)
        .parent_view_controller;
    if previous != nil && previous != this {
        remove(env, child);
    }
    () = msg![env;child willMoveToParentViewController:this];
    env.objc
        .borrow_mut::<UIViewControllerHostObject>(child)
        .parent_view_controller = this;
    env.objc
        .borrow_mut::<UIViewControllerHostObject>(this)
        .containment
        .children
        .push(child);
    // The container sends didMove after installing the child's view.
}
pub(super) fn remove(env: &mut Environment, this: id) {
    let parent = env
        .objc
        .borrow::<UIViewControllerHostObject>(this)
        .parent_view_controller;
    if parent == nil {
        return;
    }
    retain(env, this);
    () = msg![env;this willMoveToParentViewController:nil];
    let children = &mut env
        .objc
        .borrow_mut::<UIViewControllerHostObject>(parent)
        .containment
        .children;
    let owned = children
        .iter()
        .position(|&child| child == this)
        .map(|i| children.remove(i));
    env.objc
        .borrow_mut::<UIViewControllerHostObject>(this)
        .parent_view_controller = nil;
    () = msg![env;this didMoveToParentViewController:nil];
    if owned.is_some() {
        release(env, this);
    }
    release(env, this);
}
pub(super) fn begin(env: &mut Environment, this: id, appearing: bool, animated: bool) {
    retain(env, this);
    let (serial, notify) = {
        let state = &mut env
            .objc
            .borrow_mut::<UIViewControllerHostObject>(this)
            .containment;
        let notify = state.frames.is_empty() || state.target.is_none_or(|t| t.0 != appearing);
        state.serial += 1;
        let serial = state.serial;
        state.frames.push(Transition {
            serial,
            forwarded: Vec::new(),
        });
        state.target = Some((appearing, animated));
        (serial, notify)
    };
    if notify {
        if appearing {
            let _: id = msg![env;this view];
            () = msg![env;this viewWillAppear:animated];
        } else {
            () = msg![env;this viewWillDisappear:animated];
        }
    }
    let forwards: bool = msg![env;this shouldAutomaticallyForwardAppearanceMethods];
    let legacy: bool =
        msg![env;this automaticallyForwardAppearanceAndRotationMethodsToChildViewControllers];
    if forwards && legacy {
        let children = env
            .objc
            .borrow::<UIViewControllerHostObject>(this)
            .containment
            .children
            .clone();
        for &child in &children {
            retain(env, child);
        }
        for child in children {
            // Callbacks may synchronously finish or replace this transition.
            let present = env
                .objc
                .borrow::<UIViewControllerHostObject>(this)
                .containment
                .frames
                .iter()
                .any(|f| f.serial == serial);
            if !present {
                release(env, child);
                continue;
            }
            env.objc
                .borrow_mut::<UIViewControllerHostObject>(this)
                .containment
                .frames
                .iter_mut()
                .find(|f| f.serial == serial)
                .unwrap()
                .forwarded
                .push(child);
            () = msg![env;child beginAppearanceTransition:appearing animated:animated];
        }
    }
    release(env, this);
}
pub(super) fn end(env: &mut Environment, this: id) {
    let Some(frame) = env
        .objc
        .borrow_mut::<UIViewControllerHostObject>(this)
        .containment
        .frames
        .pop()
    else {
        return;
    };
    retain(env, this);
    let generation = env
        .objc
        .borrow::<UIViewControllerHostObject>(this)
        .containment
        .serial;
    for child in frame.forwarded {
        () = msg![env;child endAppearanceTransition];
        release(env, child);
    }
    let target = {
        let state = &mut env
            .objc
            .borrow_mut::<UIViewControllerHostObject>(this)
            .containment;
        if state.frames.is_empty() && state.serial == generation {
            state.target.take()
        } else {
            None
        }
    };
    if let Some((appearing, animated)) = target {
        if appearing {
            () = msg![env;this viewDidAppear:animated];
        } else {
            () = msg![env;this viewDidDisappear:animated];
        }
    }
    release(env, this);
}
pub(super) fn dispose(env: &mut Environment, this: id) {
    let state = std::mem::take(
        &mut env
            .objc
            .borrow_mut::<UIViewControllerHostObject>(this)
            .containment,
    );
    for frame in state.frames {
        for child in frame.forwarded {
            release(env, child);
        }
    }
    for child in state.children {
        if env
            .objc
            .borrow::<UIViewControllerHostObject>(child)
            .parent_view_controller
            == this
        {
            env.objc
                .borrow_mut::<UIViewControllerHostObject>(child)
                .parent_view_controller = nil;
        }
        release(env, child);
    }
}
