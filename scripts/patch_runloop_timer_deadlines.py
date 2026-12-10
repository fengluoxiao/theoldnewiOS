"""Refresh timer deadlines after callbacks mutate the registered timer set."""


def apply(root, replace_once):
    timer = root / 'src/frameworks/foundation/ns_timer.rs'
    replace_once(timer, 'use crate::Environment;', 'use crate::Environment;\nmod oldnewios_schedule;')
    source = timer.read_text(encoding='utf-8')
    start = source.index('    let overdue_by = now.duration_since(due_by);')
    end = source.index('\n    env.objc\n', start)
    source = source[:start] + '''    retain(env, timer);
    if repeats {
        env.objc.borrow_mut::<NSTimerHostObject>(timer).due_by =
            oldnewios_schedule::next_deadline(due_by, now, rust_interval);
    }
    let scheduled_next = env.objc.borrow::<NSTimerHostObject>(timer).due_by;
''' + source[end:]
    timer.write_text(source, encoding='utf-8', newline='\n')
    replace_once(timer, '    let final_due_by = env.objc.borrow::<NSTimerHostObject>(timer).due_by;', '''    // A slow callback may cross several deadlines. Skip them once; do not
    // issue an immediate burst of callbacks for frames already missed. A
    // callback's explicit fireDate change or invalidate always takes priority.
    let host = env.objc.borrow_mut::<NSTimerHostObject>(timer);
    if repeats && host.due_by == scheduled_next {
        host.due_by = scheduled_next.and_then(|due|
            oldnewios_schedule::next_deadline(due, Instant::now(), host.rust_interval));
    }
    let final_due_by = host.due_by;''')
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
