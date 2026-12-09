/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Calendar boundaries use the current Apple calendar/time-zone implementation.
use std::{ffi::c_void, ptr};
type CFRef = *const c_void;
#[link(name = "CoreFoundation", kind = "framework")]
extern "C" {
    static kCFGregorianCalendar: CFRef;
    fn CFCalendarCreateWithIdentifier(allocator: CFRef, identifier: CFRef) -> CFRef;
    fn CFCalendarSetTimeZone(calendar: CFRef, zone: CFRef);
    fn CFCalendarSetFirstWeekday(calendar: CFRef, weekday: isize);
    fn CFCalendarGetTimeRangeOfUnit(
        calendar: CFRef,
        unit: usize,
        time: f64,
        start: *mut f64,
        interval: *mut f64,
    ) -> u8;
    fn CFStringCreateWithBytes(
        allocator: CFRef,
        bytes: *const u8,
        count: isize,
        encoding: u32,
        external: u8,
    ) -> CFRef;
    fn CFTimeZoneCreateWithName(allocator: CFRef, name: CFRef, try_abbreviation: u8) -> CFRef;
    fn CFTimeZoneCreateWithTimeIntervalFromGMT(allocator: CFRef, seconds: f64) -> CFRef;
    fn CFRelease(object: CFRef);
}
struct Owned(CFRef);
impl Drop for Owned {
    fn drop(&mut self) {
        if !self.0.is_null() {
            unsafe { CFRelease(self.0) };
        }
    }
}
pub(super) fn range(
    unit: u32,
    time: f64,
    name: Option<&str>,
    offset: i32,
    first_weekday: i32,
) -> Option<(f64, f64)> {
    if !time.is_finite()
        || !matches!(
            unit,
            2 | 4 | 8 | 16 | 32 | 64 | 128 | 256 | 512 | 1024 | 4096 | 8192 | 16384
        )
    {
        return None;
    }
    unsafe {
        let calendar = Owned(CFCalendarCreateWithIdentifier(
            ptr::null(),
            kCFGregorianCalendar,
        ));
        if calendar.0.is_null() {
            return None;
        }
        let zone = name
            .and_then(|name| {
                let string = Owned(CFStringCreateWithBytes(
                    ptr::null(),
                    name.as_ptr(),
                    name.len() as isize,
                    0x08000100,
                    0,
                ));
                if string.0.is_null() {
                    return None;
                }
                let zone = CFTimeZoneCreateWithName(ptr::null(), string.0, 1);
                if zone.is_null() {
                    None
                } else {
                    Some(Owned(zone))
                }
            })
            .unwrap_or_else(|| {
                Owned(CFTimeZoneCreateWithTimeIntervalFromGMT(
                    ptr::null(),
                    offset as f64,
                ))
            });
        if zone.0.is_null() {
            return None;
        }
        CFCalendarSetTimeZone(calendar.0, zone.0);
        if (1..=7).contains(&first_weekday) {
            CFCalendarSetFirstWeekday(calendar.0, first_weekday as isize);
        }
        let (mut start, mut interval) = (0.0, 0.0);
        if CFCalendarGetTimeRangeOfUnit(calendar.0, unit as usize, time, &mut start, &mut interval)
            != 0
        {
            Some((start, interval))
        } else {
            None
        }
    }
}
