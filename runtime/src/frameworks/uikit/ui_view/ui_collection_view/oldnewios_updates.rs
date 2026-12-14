/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Execute collection updates, retaining completions until the layout settles.
use super::*;
use crate::{libc::blocks, Environment};

#[derive(Default)]
pub(super) struct State {
    depth: usize,
    completions: Vec<id>,
    draining: bool,
    reported: bool,
}

pub(super) fn active(env: &Environment, view: id) -> bool {
    env.objc.borrow::<UICollectionViewHostObject>(view).updates.depth != 0
}

pub(super) fn perform(env: &mut Environment, view: id, updates: id, completion: id) {
    retain(env, view);
    let copied = blocks::copy(env, completion.cast_const().cast());
    let state = &mut env.objc.borrow_mut::<UICollectionViewHostObject>(view).updates;
    state.depth += 1;
    if !std::mem::replace(&mut state.reported, true) {
        log!("[COLLECTION-UPDATE] view={:?} executing supplied blocks; completion waits for layout", view);
    }
    blocks::invoke(env, updates);
    let state = &mut env.objc.borrow_mut::<UICollectionViewHostObject>(view).updates;
    if !copied.is_null() {
        state.completions.push(copied.cast_mut().cast());
    }
    state.depth -= 1;
    if state.depth == 0 {
        oldnewios_collection::invalidate(env, view);
        () = msg![env; view layoutIfNeeded];
        complete_if_ready(env, view);
    }
    release(env, view);
}

pub(super) fn complete_if_ready(env: &mut Environment, view: id) {
    let state = &env.objc.borrow::<UICollectionViewHostObject>(view).updates;
    if state.depth != 0 || state.draining || state.completions.is_empty()
        || !oldnewios_collection::settled(env, view)
    {
        return;
    }
    retain(env, view);
    let state = &mut env.objc.borrow_mut::<UICollectionViewHostObject>(view).updates;
    state.draining = true;
    let completions = std::mem::take(&mut state.completions);
    for block in completions {
        super::super::invoke_bool_block(env, block.cast(), true);
        blocks::release_block(env, block.cast_const().cast());
    }
    let state = &mut env.objc.borrow_mut::<UICollectionViewHostObject>(view).updates;
    state.draining = false;
    // A completion can submit another batch, including while its UIView's
    // layout callback is still active. Give that batch its own settled pass.
    if !state.completions.is_empty() {
        () = msg![env; view setNeedsLayout];
    }
    release(env, view);
}

pub(super) fn cancel(env: &mut Environment, view: id) {
    let state = std::mem::take(&mut env.objc.borrow_mut::<UICollectionViewHostObject>(view).updates);
    for block in state.completions {
        blocks::release_block(env, block.cast_const().cast());
    }
}
