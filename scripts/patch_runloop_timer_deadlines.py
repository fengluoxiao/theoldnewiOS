"""Refresh timer deadlines after callbacks mutate the registered timer set."""


def apply(root, replace_once):
    replace_once(root / 'src/frameworks/foundation/ns_run_loop.rs',
        'use super::{ns_port, ns_string, ns_timer, NSTimeInterval};',
        'use super::{ns_port, ns_string, ns_timer, NSTimeInterval};\nmod oldnewios_deadlines;')
    replace_once(root / 'src/frameworks/foundation/ns_run_loop.rs',
        '        let limit = Duration::from_millis(1000 / 60);',
        '''        // The iteration uses a retained snapshot while invoking callbacks.
        // A callback can cancel itself, add a new timer, or move another
        // timer's fire date. Its next deadline was not in that snapshot.
        // Re-read the live timer set before sleeping; otherwise short chained
        // timers each incur the unrelated 16ms input-poll timeout.
        limit_sleep_time(&mut sleep_until, oldnewios_deadlines::next_timer_due(env, run_loop));
        let limit = Duration::from_millis(1000 / 60);''')
    replace_once(root / 'src/frameworks/foundation/ns_timer.rs',
        'pub(super) fn handle_timer(env: &mut Environment, timer: id) -> Option<Instant> {',
        '''pub(super) fn next_fire_time(env: &Environment, timer: id) -> Option<Instant> {
    let host = env.objc.borrow::<NSTimerHostObject>(timer);
    if host.is_running_callback { None } else { host.due_by }
}

pub(super) fn handle_timer(env: &mut Environment, timer: id) -> Option<Instant> {''')
