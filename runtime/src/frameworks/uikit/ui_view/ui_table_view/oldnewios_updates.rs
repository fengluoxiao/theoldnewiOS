use super::UITableViewHostObject;
use crate::libc::blocks;
use crate::objc::{id, msg, nil, release, retain};
use crate::Environment;

#[derive(Default)]
pub(super) struct Updates {
    depth: usize,
    reload: bool,
    completions: Vec<id>,
}

pub(super) fn begin(env: &mut Environment, table: id) {
    env.objc
        .borrow_mut::<UITableViewHostObject>(table)
        .updates
        .depth += 1;
}

pub(super) fn defer_reload(env: &mut Environment, table: id) -> bool {
    let state = &mut env.objc.borrow_mut::<UITableViewHostObject>(table).updates;
    if state.depth == 0 {
        return false;
    }
    state.reload = true;
    true
}

pub(super) fn cancel(env: &mut Environment, table: id) {
    let state = std::mem::take(&mut env.objc.borrow_mut::<UITableViewHostObject>(table).updates);
    for block in state.completions {
        blocks::release_block(env, block.cast_const().cast());
    }
}

pub(super) fn end(env: &mut Environment, table: id) {
    let state = &mut env.objc.borrow_mut::<UITableViewHostObject>(table).updates;
    if state.depth == 0 {
        return;
    }
    state.depth -= 1;
    if state.depth != 0 {
        return;
    }
    // A data source or completion may immediately start another transaction.
    let finished = std::mem::take(state);
    static FIRST_BATCH: std::sync::Once = std::sync::Once::new();
    FIRST_BATCH.call_once(|| {
        log!(
            "[TABLE-UPDATE] committing batch reload={} completions={}",
            finished.reload,
            finished.completions.len()
        );
    });
    if finished.reload {
        () = msg![env; table reloadData];
    } else {
        () = msg![env; table setNeedsLayout];
    }
    () = msg![env; table layoutIfNeeded];
    for block in finished.completions {
        super::super::invoke_bool_block(env, block.cast(), true);
        blocks::release_block(env, block.cast_const().cast());
    }
}

pub(super) fn perform(env: &mut Environment, table: id, updates: id, completion: id) {
    retain(env, table);
    let copied = blocks::copy(env, completion.cast_const().cast());
    begin(env, table);
    if updates != nil {
        blocks::invoke(env, updates);
    }
    if !copied.is_null() {
        env.objc
            .borrow_mut::<UITableViewHostObject>(table)
            .updates
            .completions
            .push(copied.cast_mut().cast());
    }
    end(env, table);
    release(env, table);
}
