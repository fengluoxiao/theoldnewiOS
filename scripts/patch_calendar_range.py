"""Bridge NSCalendar unit boundaries without exposing guest pointers to Apple APIs."""


def apply(root, replace_once):
    path = root / 'src/frameworks/foundation/ns_calendar.rs'
    replace_once(path, 'pub const CLASSES: ClassExports = objc_classes! {',
                 'mod oldnewios_range;\n\npub const CLASSES: ClassExports = objc_classes! {')
    before = '- (id)components:(NSCalendarUnit)unit_flags fromDate:(id)date { // NSDate *'
    method = '''// ARM32 NSDate ** and double * stay in guest memory. Only values cross FFI.
- (bool)rangeOfUnit:(NSCalendarUnit)unit startDate:(crate::mem::MutPtr<id>)start_date
          interval:(crate::mem::MutPtr<NSTimeInterval>)interval forDate:(id)date {
    if date == nil { return false; }
    let time: NSTimeInterval = msg![env; date timeIntervalSinceReferenceDate];
    let host = env.objc.borrow::<NSCalendarHostObject>(this);
    let (zone, first_weekday) = (host.time_zone, host.first_weekday);
    let (name, offset) = if zone == nil { (None, 0) } else {
        let name: id = msg![env; zone name];
        let name = if name == nil { None } else {
            Some(crate::frameworks::foundation::ns_string::to_rust_string(env, name))
        };
        let offset: NSInteger = msg![env; zone secondsFromGMT];
        (name, offset)
    };
    let Some((start, duration)) = oldnewios_range::range(unit, time, name.as_deref(), offset, first_weekday) else {
        return false;
    };
    if !start_date.is_null() {
        let result: id = msg_class![env; NSDate dateWithTimeIntervalSinceReferenceDate:start];
        env.mem.write(start_date, result);
    }
    if !interval.is_null() { env.mem.write(interval, duration); }
    true
}

'''
    replace_once(path, before, method + before)
