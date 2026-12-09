//! Include timers added or rescheduled by callbacks before the run loop waits.
use super::*;

pub(super) fn next_timer_due(env: &Environment, run_loop: id) -> Option<Instant> {
    env.objc.borrow::<NSRunLoopHostObject>(run_loop).timers.iter()
        .filter_map(|&timer| ns_timer::next_fire_time(env, timer))
        .min()
}
