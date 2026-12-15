/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Legacy ARM32 layouts and argument words, native CoreMedia time semantics.
use crate::Environment;
pub use super::oldnewios_time_layout::{CMTime, CMTimeRange};
mod native;

impl From<CMTime> for native::Time {
    fn from(t: CMTime) -> Self {
        Self { value: t.value, timescale: t.timescale, flags: t.flags, epoch: t.epoch }
    }
}
impl From<native::Time> for CMTime {
    fn from(t: native::Time) -> Self {
        Self { value: t.value, timescale: t.timescale, flags: t.flags, epoch: t.epoch }
    }
}
impl From<CMTimeRange> for native::Range {
    fn from(r: CMTimeRange) -> Self { Self { start: r.start.into(), duration: r.duration.into() } }
}
impl From<native::Range> for CMTimeRange {
    fn from(r: native::Range) -> Self { Self { start: r.start.into(), duration: r.duration.into() } }
}
pub(crate) fn from_seconds(seconds: f64, timescale: i32) -> CMTime {
    unsafe { native::CMTimeMakeWithSeconds(seconds, timescale).into() }
}
macro_rules! bridge {
    ($name:ident($($arg:ident : $kind:ty),*) -> $result:ty) => {
        pub(super) fn $name(_env: &mut Environment, $($arg: $kind),*) -> $result {
            unsafe { native::$name($($arg.into()),*).into() }
        }
    };
}
bridge!(CMTimeMake(value: i64, timescale: i32) -> CMTime);
bridge!(CMTimeMakeWithEpoch(value: i64, timescale: i32, epoch: i64) -> CMTime);
bridge!(CMTimeMakeWithSeconds(seconds: f64, preferred_timescale: i32) -> CMTime);
bridge!(CMTimeGetSeconds(time: CMTime) -> f64);
bridge!(CMTimeCompare(a: CMTime, b: CMTime) -> i32);
bridge!(CMTimeAdd(a: CMTime, b: CMTime) -> CMTime);
bridge!(CMTimeSubtract(a: CMTime, b: CMTime) -> CMTime);
bridge!(CMTimeMultiply(time: CMTime, multiplier: i32) -> CMTime);
bridge!(CMTimeMultiplyByFloat64(time: CMTime, multiplier: f64) -> CMTime);
bridge!(CMTimeConvertScale(time: CMTime, scale: i32, rounding: u32) -> CMTime);
bridge!(CMTimeAbsoluteValue(time: CMTime) -> CMTime);
bridge!(CMTimeMinimum(a: CMTime, b: CMTime) -> CMTime);
bridge!(CMTimeMaximum(a: CMTime, b: CMTime) -> CMTime);
bridge!(CMTimeRangeMake(start: CMTime, duration: CMTime) -> CMTimeRange);
bridge!(CMTimeRangeGetEnd(range: CMTimeRange) -> CMTime);
bridge!(CMTimeRangeContainsTime(range: CMTimeRange, time: CMTime) -> u8);
bridge!(CMTimeRangeContainsTimeRange(range: CMTimeRange, other: CMTimeRange) -> u8);
bridge!(CMTimeRangeEqual(a: CMTimeRange, b: CMTimeRange) -> u8);
bridge!(CMTimeRangeGetUnion(a: CMTimeRange, b: CMTimeRange) -> CMTimeRange);
bridge!(CMTimeRangeGetIntersection(a: CMTimeRange, b: CMTimeRange) -> CMTimeRange);
