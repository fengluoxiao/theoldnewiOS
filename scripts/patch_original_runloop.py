"""Connect original framework event callbacks to the thread-owned scheduler."""
from check_callback_contracts import balanced_end, mask_noncode


def replace_function(source, name, replacement):
    start = source.index('fn ' + name + '(')
    opening = source.index('{', start)
    end = balanced_end(mask_noncode(source), opening)
    return source[:start] + replacement.strip() + source[end:]


def apply(root, replace_once):
    # These owned CF records must never fall through the legacy phantom-object
    # path merely to satisfy a Default bound. A wrong receiver is an error.
    replace_once(root/'src/objc/objects.rs',
        '    pub fn borrow<T: AnyHostObject + Default + \'static>(&self, object: id) -> &T {',
        '''    pub(crate) fn require_host_object<T: AnyHostObject + 'static>(&self, object: id) -> &T {
        self.get_host_object(object).and_then(|entry| entry.as_any().downcast_ref::<T>())
            .expect("Expected an owned host object of the exact transport type")
    }
    pub(crate) fn require_host_object_mut<T: AnyHostObject + 'static>(&mut self, object: id) -> &mut T {
        self.objects.get_mut(&object).and_then(|entry| entry.host_object.as_any_mut().downcast_mut::<T>())
            .expect("Expected an owned host object of the exact transport type")
    }
    pub fn borrow<T: AnyHostObject + Default + 'static>(&self, object: id) -> &T {''')
    path = root/'src/frameworks/core_foundation/cf_run_loop.rs'
    source = path.read_text(encoding='utf-8')
    # Remove the incompatible, unused timer representation. Real CF timers
    # are NSTimer objects, and share its callback/reentrancy/deadline logic.
    start = source.index('#[derive(Debug, Clone, Copy)]')
    end = source.index('/// `CFRunLoopSourceContext`', start)
    source = source[:start] + source[end:]
    replacements = {
        'CFRunLoopCopyCurrentMode': '''fn CFRunLoopCopyCurrentMode(env: &mut Environment, rl: CFRunLoopRef) -> CFRunLoopMode {
    oldnewios_driver::copy_mode(env, rl)
}''',
        'CFRunLoopCopyAllModes': '''fn CFRunLoopCopyAllModes(env: &mut Environment, rl: CFRunLoopRef) -> CFTypeRef {
    oldnewios_driver::copy_modes(env, rl)
}''',
        'CFRunLoopIsWaiting': '''fn CFRunLoopIsWaiting(env: &mut Environment, rl: CFRunLoopRef) -> bool {
    oldnewios_driver::is_waiting(env, rl)
}''',
        'CFRunLoopContainsObserver': '''fn CFRunLoopContainsObserver(env: &mut Environment, rl: CFRunLoopRef,
    observer: CFRunLoopObserverRef, mode: CFRunLoopMode) -> bool {
    oldnewios_driver::contains_observer(env, rl, observer, mode)
}''',
        'CFRunLoopContainsTimer': '''fn CFRunLoopContainsTimer(env: &mut Environment, rl: CFRunLoopRef,
    timer: CFRunLoopTimerRef, mode: CFRunLoopMode) -> bool {
    oldnewios_driver::contains_timer(env, rl, timer, mode)
}''',
        'CFRunLoopRunInMode': '''fn CFRunLoopRunInMode(env: &mut Environment, mode: CFRunLoopMode,
    seconds: CFTimeInterval, return_after_source_handled: bool) -> i32 {
    let current = CFRunLoopGetCurrent(env);
    let seconds = if seconds.is_nan() { 0.0 } else { seconds.max(0.0) };
    let date: id = msg_class![env; NSDate dateWithTimeIntervalSinceNow:seconds];
    let limit: f64 = msg![env; date timeIntervalSince1970];
    crate::frameworks::foundation::ns_run_loop::run_mode(env, current, mode,
        seconds == 0.0, Some(limit), return_after_source_handled)
}''',
        'CFRunLoopStop': '''fn CFRunLoopStop(env: &mut Environment, rl: CFRunLoopRef) {
    oldnewios_driver::stop(env, rl);
}''',
        'CFRunLoopWakeUp': '''fn CFRunLoopWakeUp(env: &mut Environment, rl: CFRunLoopRef) {
    oldnewios_driver::wake(env, rl);
}''',
        'CFRunLoopAddObserver': '''fn CFRunLoopAddObserver(env: &mut Environment, rl: CFRunLoopRef,
    observer: CFRunLoopObserverRef, mode: CFRunLoopMode) {
    oldnewios_driver::add_observer(env, rl, observer, mode);
}''',
        'CFRunLoopRemoveObserver': '''fn CFRunLoopRemoveObserver(env: &mut Environment, rl: CFRunLoopRef,
    observer: CFRunLoopObserverRef, mode: CFRunLoopMode) {
    oldnewios_driver::remove_observer(env, rl, observer, mode);
}''',
        'CFRunLoopObserverCreate': '''fn CFRunLoopObserverCreate(env: &mut Environment, allocator: CFAllocatorRef,
    activities: CFRunLoopActivity, repeats: bool, order: i32, callout: GuestFunction,
    context: MutPtr<oldnewios_driver::CFRunLoopObserverContext>) -> CFRunLoopObserverRef {
    oldnewios_driver::create_observer(env, allocator, activities, repeats, order, callout, context)
}''',
        'CFRunLoopObserverIsValid': '''fn CFRunLoopObserverIsValid(env: &mut Environment, observer: CFRunLoopObserverRef) -> bool {
    oldnewios_driver::observer_valid(env, observer)
}''',
        'CFRunLoopObserverInvalidate': '''fn CFRunLoopObserverInvalidate(env: &mut Environment, observer: CFRunLoopObserverRef) {
    oldnewios_driver::invalidate_observer(env, observer);
}''',
        'CFRunLoopObserverGetActivities': '''fn CFRunLoopObserverGetActivities(env: &mut Environment, observer: CFRunLoopObserverRef) -> CFRunLoopActivity {
    oldnewios_driver::observer_activities(env, observer)
}''',
        'CFRunLoopObserverDoesRepeat': '''fn CFRunLoopObserverDoesRepeat(env: &mut Environment, observer: CFRunLoopObserverRef) -> bool {
    oldnewios_driver::observer_repeats(env, observer)
}''',
        'CFRunLoopObserverGetOrder': '''fn CFRunLoopObserverGetOrder(env: &mut Environment, observer: CFRunLoopObserverRef) -> i32 {
    oldnewios_driver::observer_order(env, observer)
}''',
        'CFRunLoopTimerCreate': '''fn CFRunLoopTimerCreate(env: &mut Environment, allocator: CFAllocatorRef,
    fire_date: f64, interval: f64, flags: u32, order: i32, callout: GuestFunction,
    context: MutPtr<super::cf_run_loop_timer::CFRunLoopTimerContext>) -> CFRunLoopTimerRef {
    super::cf_run_loop_timer::create(env, allocator, fire_date, interval, flags, order, callout, context)
}''',
        'CFRunLoopRemoveTimer': '''fn CFRunLoopRemoveTimer(env: &mut Environment, rl: CFRunLoopRef,
    timer: CFRunLoopTimerRef, mode: CFRunLoopMode) {
    oldnewios_driver::remove_timer(env, rl, timer, mode);
}''',
        'CFRunLoopTimerIsValid': '''fn CFRunLoopTimerIsValid(env: &mut Environment, timer: CFRunLoopTimerRef) -> bool {
    msg![env; timer isValid]
}''',
        'CFRunLoopTimerInvalidate': '''fn CFRunLoopTimerInvalidate(env: &mut Environment, timer: CFRunLoopTimerRef) {
    () = msg![env; timer invalidate];
}''',
        'CFRunLoopTimerGetNextFireDate': '''fn CFRunLoopTimerGetNextFireDate(env: &mut Environment, timer: CFRunLoopTimerRef) -> f64 {
    super::cf_run_loop_timer::fire_date(env, timer)
}''',
        'CFRunLoopTimerSetNextFireDate': '''fn CFRunLoopTimerSetNextFireDate(env: &mut Environment, timer: CFRunLoopTimerRef, fire_date: f64) {
    super::cf_run_loop_timer::set_fire_date(env, timer, fire_date);
}''',
        'CFRunLoopTimerGetInterval': '''fn CFRunLoopTimerGetInterval(env: &mut Environment, timer: CFRunLoopTimerRef) -> f64 {
    super::cf_run_loop_timer::interval(env, timer)
}''',
        'CFRunLoopTimerDoesRepeat': '''fn CFRunLoopTimerDoesRepeat(env: &mut Environment, timer: CFRunLoopTimerRef) -> bool {
    super::cf_run_loop_timer::interval(env, timer) > 0.0
}''',
        'CFRunLoopTimerGetOrder': '''fn CFRunLoopTimerGetOrder(env: &mut Environment, timer: CFRunLoopTimerRef) -> i32 {
    super::cf_run_loop_timer::order(env, timer)
}''',
    }
    for name, replacement in replacements.items(): source = replace_function(source, name, replacement)
    source += '\npub(crate) mod oldnewios_driver;\n'
    path.write_text(source, encoding='utf-8', newline='\n')
    path = root/'src/frameworks/core_foundation.rs'
    replace_once(path, '        cf_run_loop::CLASSES,', '        cf_run_loop::CLASSES,\n        cf_run_loop::oldnewios_driver::CLASSES,')
    replace_once(path, '        cf_run_loop::FUNCTIONS,', '        cf_run_loop::FUNCTIONS,\n        cf_run_loop::oldnewios_driver::FUNCTIONS,')
    # Keep CFGetTypeID(NSTimer subclass) consistent with CFRunLoopTimerGetTypeID.
    replace_once(root/'src/frameworks/core_foundation/cf_type.rs', '"NSNumber", "NSURL"] {', '"NSNumber", "NSURL", "NSTimer"] {')

    path = root/'src/frameworks/foundation/ns_run_loop.rs'
    source = path.read_text(encoding='utf-8')
    source = source.replace('    timers: Vec<id>,', '    pub(crate) timers: Vec<id>,')
    source = source.replace('    audio_units: Vec<AudioUnit>,', '    pub(crate) audio_units: Vec<AudioUnit>,')
    source = source.replace('    audio_queues: Vec<AudioQueueRef>,', '    pub(crate) audio_queues: Vec<AudioQueueRef>,')
    source = source.replace('    ports: Vec<id>,', '    pub(crate) ports: Vec<id>,')
    source = source.replace('    pub(crate) stopped: bool,', '    pub(crate) driver: crate::frameworks::core_foundation::cf_run_loop::oldnewios_driver::LoopState,')
    source = source.replace('            stopped: false,', '            driver: Default::default(),')
    source = source.replace('use super::{ns_port,', 'use crate::frameworks::core_foundation::cf_run_loop::oldnewios_driver as driver;\nuse super::{ns_port,')
    source = source.replace('- (bool)runMode:(id)_mode', '- (bool)runMode:(id)mode')
    source = source.replace('    run_run_loop(env, this, /* single_iteration: */ true, time_limit);\n    true',
        '    run_mode(env, this, mode, true, time_limit, false) != 1')
    # Record additional registrations before the existing unique timer check.
    source = source.replace('    if env.objc.borrow::<NSRunLoopHostObject>(this).timers.contains(&timer) {',
        '    driver::add_timer_mode(env, this, timer, mode);\n    driver::wake(env, this);\n    if env.objc.borrow::<NSRunLoopHostObject>(this).timers.contains(&timer) {')
    source = source.replace('pub(super) fn remove_timer(', 'pub(crate) fn remove_timer(')
    source = source.replace('    let NSRunLoopHostObject { timers, .. } = env.objc.borrow_mut(run_loop);',
        '    driver::forget_timer(env, run_loop, timer);\n    let NSRunLoopHostObject { timers, .. } = env.objc.borrow_mut(run_loop);')
    signature = '''pub fn run_run_loop(
    env: &mut Environment,
    run_loop: id,
    single_iteration: bool,
    unix_time_limit: Option<f64>,
) {'''
    assert source.count(signature) == 1
    source = source.replace(signature, signature + '''
    let mode = ns_string::get_static_str(env, kCFRunLoopDefaultMode);
    run_mode(env, run_loop, mode, single_iteration, unix_time_limit, false);
}

pub(crate) fn run_mode(env: &mut Environment, run_loop: id, mode: id,
    single_iteration: bool, unix_time_limit: Option<f64>, return_after_source: bool) -> i32 {
    driver::enter(env, run_loop, mode);
    let result;
''')
    source = source.replace('    loop {\n        let mut sleep_until = None;', '''    loop {
        let mut sleep_until = None;
        driver::notify(env, run_loop, 1 << 1);
        driver::notify(env, run_loop, 1 << 2);
        driver::perform_blocks(env, run_loop);''')
    source = source.replace('        ca_transaction::State::commit_implicit_transaction(env);', '')
    start = source.index('            // Keep pumping events and timers so a foreground transition is observed.')
    end = source.index('\n        assert!(timers_tmp.is_empty());', start)
    presentation = source[start:end]
    # Move transaction/layout and presentation after source/timer callbacks.
    assert presentation.endswith('        }\n')
    presentation = presentation[:-len('        }\n')]
    source = source[:start] + '        }\n' + source[end:]
    source = source.replace('            let next_due = ns_timer::handle_timer(env, timer);',
        '            let next_due = if driver::timer_active(env, run_loop, timer) { ns_timer::handle_timer(env, timer) } else { None };')
    source = source.replace('        // Retain the timers in case a timer cancels another timer',
        '        timers_tmp.sort_by_key(|&timer| crate::frameworks::core_foundation::cf_run_loop_timer::order(env, timer));\n'
        '        // Retain the timers in case a timer cancels another timer')
    start = source.index('        limit_sleep_time(&mut sleep_until, oldnewios_deadlines::next_timer_due')
    end = source.index('\n}\n\n/// Helper method', start)
    source = source[:start] + '''        driver::perform_blocks(env, run_loop);
        if driver::stopped(env, run_loop) { result = 2; break; }
        if return_after_source && driver::source_handled(env, run_loop) { result = 4; break; }
        if !driver::has_work(env, run_loop) { result = 1; break; }
        if single_iteration { result = 3; break; }
        let limit_reached = unix_time_limit.is_some_and(|limit| SystemTime::now()
            .duration_since(UNIX_EPOCH).unwrap().as_secs_f64() >= limit);
        if limit_reached { result = 3; break; }
        driver::notify(env, run_loop, 1 << 5);
        ca_transaction::State::commit_implicit_transaction(env);
        if is_main_run_loop {
''' + presentation + '''        }
        if driver::stopped(env, run_loop) { result = 2; break; }
        limit_sleep_time(&mut sleep_until, driver::next_timer_due(env, run_loop));
        let mut limit = Duration::from_millis(1000 / 60);
        if let Some(end) = unix_time_limit {
            let now = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_secs_f64();
            limit = limit.min(Duration::from_secs_f64((end - now).max(0.0)));
        }
        if !driver::take_wakeup(env, run_loop) {
            driver::waiting(env, run_loop, true);
            env.sleep(sleep_until.map_or(limit, |i| i.saturating_duration_since(Instant::now()).min(limit)));
            driver::waiting(env, run_loop, false);
        }
        driver::notify(env, run_loop, 1 << 6);
    }
    driver::leave(env, run_loop);
    // Exit observers may flush original framework layout. Polling callers
    // also need a transaction/presentation pass although they never waited.
    ca_transaction::State::commit_implicit_transaction(env);
    if is_main_run_loop {
        crate::frameworks::gl_kit::pump(env);
        core_animation::recomposite_if_necessary(env, false);
    }
    result''' + source[end:]
    source = source.replace('log_once!("Main NSRunLoop reached its first iteration (app finished launching)");',
        'log_once!("Main NSRunLoop reached its first iteration");')
    path.write_text(source, encoding='utf-8', newline='\n')
    path = root/'src/frameworks/foundation/ns_timer.rs'
    replace_once(path, 'pub(super) fn next_fire_time(', 'pub(crate) fn next_fire_time(')
    replace_once(path, 'pub(super) fn set_run_loop(', 'pub(crate) fn set_run_loop(')
    replace_once(path, '    if run_loop_to_remove != crate::objc::nil {',
        '''    crate::frameworks::core_foundation::cf_run_loop_timer::invalidated(env, this);
    if run_loop_to_remove != crate::objc::nil {''')
    with path.open('a', encoding='utf-8', newline='\n') as output:
        output.write('''
/// Checked access for the CF timer transport, without invoking guest getters
/// on every timer in each frame or fabricating an NSTimer record.
pub(crate) fn transport_target(env: &Environment, timer: id) -> Option<id> {
    env.objc.get_host_object(timer)?.as_any().downcast_ref::<NSTimerHostObject>()
        .map(|timer| timer.target)
}
''')
