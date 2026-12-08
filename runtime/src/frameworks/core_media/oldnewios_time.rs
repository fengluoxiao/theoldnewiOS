/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Legacy ARM32 layouts and argument words, native CoreMedia time semantics.
use crate::{abi::GuestArg, Environment};
mod native;

#[repr(C, packed)]
#[derive(Clone, Copy, Debug)]
pub struct CMTime {
    pub value: i64,
    pub timescale: i32,
    pub flags: u32,
    pub epoch: i64,
}
unsafe impl crate::mem::SafeRead for CMTime {}
crate::abi::impl_GuestRet_for_large_struct!(CMTime);
impl GuestArg for CMTime {
    const REG_COUNT: usize = 6;
    fn from_regs(regs: &[u32]) -> Self {
        Self { value: i64::from_regs(&regs[..2]), timescale: regs[2] as i32,
               flags: regs[3], epoch: i64::from_regs(&regs[4..6]) }
    }
    fn to_regs(self, regs: &mut [u32]) {
        regs[..6].copy_from_slice(&[self.value as u32, (self.value >> 32) as u32,
            self.timescale as u32, self.flags, self.epoch as u32, (self.epoch >> 32) as u32]);
    }
}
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
#[repr(C, packed)]
#[derive(Clone, Copy, Debug)]
pub struct CMTimeRange { pub start: CMTime, pub duration: CMTime }
unsafe impl crate::mem::SafeRead for CMTimeRange {}
crate::abi::impl_GuestRet_for_large_struct!(CMTimeRange);
impl GuestArg for CMTimeRange {
    const REG_COUNT: usize = 12;
    fn from_regs(regs: &[u32]) -> Self {
        Self { start: CMTime::from_regs(&regs[..6]), duration: CMTime::from_regs(&regs[6..12]) }
    }
    fn to_regs(self, regs: &mut [u32]) {
        self.start.to_regs(&mut regs[..6]);
        self.duration.to_regs(&mut regs[6..12]);
    }
}
impl From<CMTimeRange> for native::Range {
    fn from(r: CMTimeRange) -> Self { Self { start: r.start.into(), duration: r.duration.into() } }
}
impl From<native::Range> for CMTimeRange {
    fn from(r: native::Range) -> Self { Self { start: r.start.into(), duration: r.duration.into() } }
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
bridge!(CMTimeGetAbsoluteValue(time: CMTime) -> CMTime);
bridge!(CMTimeMinimum(a: CMTime, b: CMTime) -> CMTime);
bridge!(CMTimeMaximum(a: CMTime, b: CMTime) -> CMTime);
bridge!(CMTimeRangeMake(start: CMTime, duration: CMTime) -> CMTimeRange);
bridge!(CMTimeRangeGetEnd(range: CMTimeRange) -> CMTime);
bridge!(CMTimeRangeContainsTime(range: CMTimeRange, time: CMTime) -> u8);
bridge!(CMTimeRangeContainsTimeRange(range: CMTimeRange, other: CMTimeRange) -> u8);
bridge!(CMTimeRangeEqual(a: CMTimeRange, b: CMTimeRange) -> u8);
bridge!(CMTimeRangeGetUnion(a: CMTimeRange, b: CMTimeRange) -> CMTimeRange);
bridge!(CMTimeRangeGetIntersection(a: CMTimeRange, b: CMTimeRange) -> CMTimeRange);
