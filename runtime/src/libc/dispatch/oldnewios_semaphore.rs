/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Counting semaphores use the same scheduler as pthread/NSOperation workers.
//! A successful wait consumes a real signal, never an unfinished read buffer.
use super::*;
use crate::libc::semaphore::{host_create_semaphore, host_destroy_semaphore};
use std::time::{Duration, SystemTime};

pub(super) struct Semaphore {
    references: u32,
    waiters: u32,
}

// Guest mach_absolute_time has a 1/1 nanosecond timebase and this same epoch.
fn monotonic(env: &Environment) -> u64 {
    env.startup_time.elapsed().as_nanos().min(i64::MAX as u128) as u64
}
fn wall_now() -> u64 {
    SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos()
        .min(i64::MAX as u128) as u64
}
fn add_delta(base: u64, delta: i64, wall: bool) -> u64 {
    let result = i128::from(base) + i128::from(delta);
    if result > i128::from(i64::MAX) {
        return DISPATCH_TIME_FOREVER;
    }
    // -1 is FOREVER, so an expired wall deadline must use the past-deadline
    // sentinel 1 rather than wrapping a clamped epoch of 1 into FOREVER.
    if result <= 1 {
        return 1;
    }
    let result = result as u64;
    if wall {
        result.wrapping_neg()
    } else {
        result
    }
}
pub(super) fn dispatch_time(env: &mut Environment, when: u64, delta: i64) -> u64 {
    match when {
        DISPATCH_TIME_FOREVER => DISPATCH_TIME_FOREVER,
        DISPATCH_TIME_NOW => add_delta(monotonic(env), delta, false),
        value if (value as i64) < 0 => add_delta(value.wrapping_neg(), delta, true),
        value => add_delta(value, delta, false),
    }
}
pub(super) fn dispatch_walltime(env: &mut Environment, spec: ConstVoidPtr, delta: i64) -> u64 {
    let base = if spec.is_null() {
        wall_now()
    } else {
        // Darwin ARM32 timespec contains two signed 32-bit longs.
        let words = spec.cast::<i32>();
        let seconds = env.mem.read(words);
        let nanos = env.mem.read(words + 1);
        (i128::from(seconds) * 1_000_000_000 + i128::from(nanos)).clamp(1, i128::from(i64::MAX))
            as u64
    };
    add_delta(base, delta, true)
}

// dispatch_semaphore_create takes long, which is FOUR bytes on guest iOS.
// Reading an i64 here incorrectly includes the caller's unrelated r1 value.
pub(super) fn dispatch_semaphore_create(env: &mut Environment, value: i32) -> dispatch_semaphore_t {
    if value < 0 {
        return Ptr::null();
    }
    let sem = host_create_semaphore(env, value as u32).cast();
    env.libc_state.dispatch.semaphores.insert(
        sem.to_bits(),
        Semaphore {
            references: 1,
            waiters: 0,
        },
    );
    sem
}
pub(super) fn dispatch_semaphore_wait(
    env: &mut Environment,
    sem: dispatch_semaphore_t,
    timeout: u64,
) -> i32 {
    assert!(
        env.libc_state
            .dispatch
            .semaphores
            .contains_key(&sem.to_bits()),
        "invalid dispatch semaphore"
    );
    if env.sem_decrement(sem.cast(), false) {
        return 0;
    }
    if timeout == DISPATCH_TIME_NOW {
        return 1;
    }
    env.libc_state
        .dispatch
        .semaphores
        .get_mut(&sem.to_bits())
        .unwrap()
        .waiters += 1;
    let result = if timeout == DISPATCH_TIME_FOREVER {
        env.sem_decrement(sem.cast(), true);
        0
    } else {
        // Timed waits yield only this guest coroutine. The scheduler continues
        // running producers; no host thread sleep or invented completion.
        loop {
            let (deadline, now) = if (timeout as i64) < 0 {
                (timeout.wrapping_neg(), wall_now())
            } else {
                (timeout, monotonic(env))
            };
            if now >= deadline {
                break 1;
            }
            env.sleep(Duration::from_nanos((deadline - now).min(1_000_000)));
            if env.sem_decrement(sem.cast(), false) {
                break 0;
            }
        }
    };
    env.libc_state
        .dispatch
        .semaphores
        .get_mut(&sem.to_bits())
        .unwrap()
        .waiters -= 1;
    result
}
pub(super) fn dispatch_semaphore_signal(env: &mut Environment, sem: dispatch_semaphore_t) -> i32 {
    let waiters = env
        .libc_state
        .dispatch
        .semaphores
        .get(&sem.to_bits())
        .expect("invalid dispatch semaphore")
        .waiters;
    let available = env
        .libc_state
        .semaphore
        .open_semaphores
        .get(&sem.cast())
        .unwrap()
        .borrow()
        .value;
    let waiting = u64::from(waiters) > available.max(0) as u64;
    env.sem_increment(sem.cast());
    i32::from(waiting)
}
pub(super) fn retain(env: &mut Environment, object: MutVoidPtr) {
    if let Some(sem) = env
        .libc_state
        .dispatch
        .semaphores
        .get_mut(&object.to_bits())
    {
        sem.references = sem
            .references
            .checked_add(1)
            .expect("dispatch retain overflow");
    }
}
pub(super) fn release(env: &mut Environment, object: MutVoidPtr) {
    let Some(sem) = env
        .libc_state
        .dispatch
        .semaphores
        .get_mut(&object.to_bits())
    else {
        return;
    };
    assert!(sem.references > 0);
    sem.references -= 1;
    if sem.references != 0 {
        return;
    }
    assert_eq!(
        sem.waiters, 0,
        "releasing a dispatch semaphore with active waiters"
    );
    env.libc_state.dispatch.semaphores.remove(&object.to_bits());
    host_destroy_semaphore(env, object.cast());
}
