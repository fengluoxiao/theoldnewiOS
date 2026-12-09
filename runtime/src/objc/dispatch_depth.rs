/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Recursion depth belongs to a guest thread's coroutine stack.
use std::{cell::RefCell, rc::Rc};

#[derive(Default)]
pub(super) struct DispatchDepths {
    threads: RefCell<Vec<usize>>,
}

impl DispatchDepths {
    pub(super) fn enter(self: &Rc<Self>, thread: usize) -> DispatchGuard {
        let mut threads = self.threads.borrow_mut();
        if thread >= threads.len() {
            threads.resize(thread + 1, 0);
        }
        threads[thread] += 1;
        DispatchGuard {
            owner: Rc::clone(self),
            thread,
            depth: threads[thread],
        }
    }
}

pub(super) struct DispatchGuard {
    owner: Rc<DispatchDepths>,
    thread: usize,
    depth: usize,
}

impl DispatchGuard {
    pub(super) fn depth(&self) -> usize {
        self.depth
    }
}

impl Drop for DispatchGuard {
    fn drop(&mut self) {
        self.owner.threads.borrow_mut()[self.thread] -= 1;
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn suspended_guest_threads_do_not_add_their_stacks_together() {
        let depths = Rc::new(DispatchDepths::default());
        let mut suspended = Vec::new();
        for thread in 0..64 {
            for depth in 1..=8 {
                let guard = depths.enter(thread);
                assert_eq!(guard.depth(), depth);
                suspended.push(guard);
            }
        }
        // 512 suspended dispatches span 64 independent coroutine stacks.
        assert_eq!(depths.enter(0).depth(), 9);
        drop(suspended);
        for thread in 0..64 {
            assert_eq!(depths.enter(thread).depth(), 1);
        }
    }

    #[test]
    fn genuine_recursion_still_reaches_the_existing_limit() {
        let depths = Rc::new(DispatchDepths::default());
        let mut guards = Vec::new();
        for depth in 1..=257 {
            let guard = depths.enter(3);
            assert_eq!(guard.depth(), depth);
            guards.push(guard);
        }
        assert!(guards.last().unwrap().depth() > 256);
        assert_eq!(depths.enter(4).depth(), 1);
        drop(guards);
        assert_eq!(depths.enter(3).depth(), 1);
    }

    #[test]
    fn runtime_instances_have_independent_counters() {
        let first = Rc::new(DispatchDepths::default());
        let second = Rc::new(DispatchDepths::default());
        let a = first.enter(0);
        let b = second.enter(0);
        assert_eq!((a.depth(), b.depth()), (1, 1));
        drop(a);
        assert_eq!(second.enter(0).depth(), 2);
        drop(b);
        assert_eq!(second.enter(0).depth(), 1);
    }

    #[test]
    fn unwind_restores_only_its_own_guest_thread() {
        let depths = Rc::new(DispatchDepths::default());
        let outer = depths.enter(0);
        let failed = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _a = depths.enter(1);
            let _b = depths.enter(1);
            panic!("synthetic guest failure");
        }));
        assert!(failed.is_err());
        assert_eq!(depths.enter(1).depth(), 1);
        assert_eq!(depths.enter(0).depth(), 2);
        drop(outer);
        assert_eq!(depths.enter(0).depth(), 1);
    }

    #[test]
    fn guards_survive_environment_moves_and_release_the_owner() {
        let depths = Rc::new(DispatchDepths::default());
        let weak = Rc::downgrade(&depths);
        let guard = depths.enter(17);
        drop(depths);
        assert!(weak.upgrade().is_some());
        drop(guard);
        assert!(weak.upgrade().is_none());
    }
}
