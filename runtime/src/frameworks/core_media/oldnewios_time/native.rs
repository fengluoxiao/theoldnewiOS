/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Only value types cross into the current Apple CoreMedia implementation.
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Time {
    pub value: i64,
    pub timescale: i32,
    pub flags: u32,
    pub epoch: i64,
}
#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Range {
    pub start: Time,
    pub duration: Time,
}
#[link(name = "CoreMedia", kind = "framework")]
extern "C" {
    pub fn CMTimeMake(value: i64, timescale: i32) -> Time;
    pub fn CMTimeMakeWithEpoch(value: i64, timescale: i32, epoch: i64) -> Time;
    pub fn CMTimeMakeWithSeconds(seconds: f64, preferred_timescale: i32) -> Time;
    pub fn CMTimeGetSeconds(time: Time) -> f64;
    pub fn CMTimeCompare(a: Time, b: Time) -> i32;
    pub fn CMTimeAdd(a: Time, b: Time) -> Time;
    pub fn CMTimeSubtract(a: Time, b: Time) -> Time;
    pub fn CMTimeMultiply(time: Time, multiplier: i32) -> Time;
    pub fn CMTimeMultiplyByFloat64(time: Time, multiplier: f64) -> Time;
    pub fn CMTimeConvertScale(time: Time, scale: i32, rounding: u32) -> Time;
    pub fn CMTimeGetAbsoluteValue(time: Time) -> Time;
    pub fn CMTimeMinimum(a: Time, b: Time) -> Time;
    pub fn CMTimeMaximum(a: Time, b: Time) -> Time;
    pub fn CMTimeRangeMake(start: Time, duration: Time) -> Range;
    pub fn CMTimeRangeGetEnd(range: Range) -> Time;
    pub fn CMTimeRangeContainsTime(range: Range, time: Time) -> u8;
    pub fn CMTimeRangeContainsTimeRange(range: Range, other: Range) -> u8;
    pub fn CMTimeRangeEqual(a: Range, b: Range) -> u8;
    pub fn CMTimeRangeGetUnion(a: Range, b: Range) -> Range;
    pub fn CMTimeRangeGetIntersection(a: Range, b: Range) -> Range;
}
