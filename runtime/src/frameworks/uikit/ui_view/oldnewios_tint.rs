/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Inherited view tint changes invalidate the actual descendants.
use super::UIViewHostObject;
use crate::{
    objc::{id, msg, nil, release, retain},
    Environment,
};
pub(super) fn changed(env: &mut Environment, view: id) {
    retain(env, view);
    () = msg![env;view tintColorDidChange];
    () = msg![env;view setNeedsDisplay];
    let children = env.objc.borrow::<UIViewHostObject>(view).subviews.clone();
    for &child in &children {
        retain(env, child);
    }
    for child in children {
        let h = env.objc.borrow::<UIViewHostObject>(child);
        if h.superview == view && h.tint_color == nil {
            changed(env, child);
        }
        release(env, child);
    }
    release(env, view);
}
