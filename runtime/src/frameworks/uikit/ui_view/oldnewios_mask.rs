/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! A mask is owned separately from subviews, while its layer supplies coverage.
use super::*;
use std::collections::HashSet;

pub(super) fn set(env: &mut Environment, this: id, mask: id) {
    let old = env.objc.borrow::<UIViewHostObject>(this).mask_view;
    if old == mask { return; }
    let mut pending = vec![mask];
    let mut seen = HashSet::new();
    while let Some(view) = pending.pop() {
        if view == nil || !seen.insert(view) { continue; }
        if view == this { log!("[LAYER-MASK] rejected cyclic view mask"); return; }
        let h = env.objc.borrow::<UIViewHostObject>(view);
        pending.extend(h.subviews.iter().copied());
        pending.push(h.mask_view);
    }
    retain(env, mask);
    if mask != nil {
        let owner = env.objc.borrow::<UIViewHostObject>(mask).mask_owner;
        if owner != nil && owner != this { set(env, owner, nil); }
        let parent = env.objc.borrow::<UIViewHostObject>(mask).superview;
        if parent != nil { () = msg![env;mask removeFromSuperview]; }
        env.objc.borrow_mut::<UIViewHostObject>(mask).mask_owner = this;
    }
    let layer = env.objc.borrow::<UIViewHostObject>(this).layer;
    let mask_layer = if mask == nil { nil } else { env.objc.borrow::<UIViewHostObject>(mask).layer };
    env.objc.borrow_mut::<UIViewHostObject>(this).mask_view = mask;
    () = msg![env;layer setMask:mask_layer];
    if old != nil {
        env.objc.borrow_mut::<UIViewHostObject>(old).mask_owner = nil;
        release(env, old);
    }
    oldnewios_layout::invalidate(env, this);
    if mask != nil { oldnewios_layout::invalidate(env, mask); }
}

pub(super) fn dispose(env: &mut Environment, this: id) {
    let mask = env.objc.borrow::<UIViewHostObject>(this).mask_view;
    if mask != nil { set(env, this, nil); }
}
