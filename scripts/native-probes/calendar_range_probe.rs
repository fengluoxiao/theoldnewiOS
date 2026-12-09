/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Real Apple calendar ranges, translated through ARM32 Objective-C arguments.
use crate::{
    mem::MutPtr,
    objc::{id, msg, msg_class, nil, release},
    Environment,
};
fn check(env: &mut Environment, calendar: id, unit: u32, time: f64, start: f64, duration: f64) {
    let date: id = msg_class![env; NSDate dateWithTimeIntervalSinceReferenceDate:time];
    let output = env.mem.alloc_and_write(nil);
    let interval = env.mem.alloc_and_write(-1.0f64);
    let passed: bool =
        msg![env; calendar rangeOfUnit:unit startDate:output interval:interval forDate:date];
    assert!(passed);
    let result: id = env.mem.read(output);
    let actual: f64 = msg![env; result timeIntervalSinceReferenceDate];
    assert_eq!(actual, start);
    assert_eq!(env.mem.read(interval), duration);
    let no_date = MutPtr::<id>::null();
    let no_interval = MutPtr::<f64>::null();
    let passed: bool =
        msg![env; calendar rangeOfUnit:unit startDate:no_date interval:no_interval forDate:date];
    assert!(passed, "optional out parameters can both be null");
    env.mem.write(output, id::from_bits(0x1234));
    env.mem.write(interval, -2.0f64);
    let passed: bool =
        msg![env; calendar rangeOfUnit:unit startDate:output interval:interval forDate:nil];
    assert!(!passed);
    assert_eq!(env.mem.read(output).to_bits(), 0x1234);
    assert_eq!(env.mem.read(interval), -2.0);
    env.mem.free(output.cast());
    env.mem.free(interval.cast());
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let identifier =
        crate::frameworks::foundation::ns_string::get_static_str(env, "NSGregorianCalendar");
    let calendar: id = msg_class![env; NSCalendar alloc];
    let calendar: id = msg![env; calendar initWithCalendarIdentifier:identifier];
    // Leap February, UTC; the default guest calendar model uses UTC.
    check(env, calendar, 8, 730468800.0, 728438400.0, 29.0 * 86400.0);
    check(env, calendar, 4, 730468800.0, 725760000.0, 366.0 * 86400.0);
    let name = crate::frameworks::foundation::ns_string::get_static_str(env, "America/New_York");
    let zone: id = msg_class![env; NSTimeZone timeZoneWithName:name];
    let _: () = msg![env; calendar setTimeZone:zone];
    // Midnight-to-midnight around the 2024 spring/fall DST transitions.
    check(env, calendar, 16, 731764800.0, 731739600.0, 23.0 * 3600.0);
    check(env, calendar, 16, 752328000.0, 752299200.0, 25.0 * 3600.0);
    let zone: id = msg_class![env; NSTimeZone timeZoneForSecondsFromGMT:19800i32];
    let _: () = msg![env; calendar setTimeZone:zone];
    check(env, calendar, 16, 730468800.0, 730405800.0, 86400.0);
    release(env, calendar);
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-CALENDAR-RANGE-TEST] native iOS27 ARM32 date/interval outputs, null outputs, nil-date guards, leap month/year, named-zone 23/25-hour DST days and fixed-offset boundaries passed");
}
