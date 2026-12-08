#![cfg(target_vendor = "apple")]
#[path = "../../../runtime/src/frameworks/core_media/oldnewios_time/native.rs"]
mod native;
use native::*;

#[test]
fn rational_comparison_keeps_precision_and_epoch() {
    unsafe {
        let a = CMTimeMake(9_007_199_254_740_992, 1);
        let b = CMTimeMake(9_007_199_254_740_993, 1);
        assert_eq!(CMTimeCompare(a,b), -1);
        let later = CMTimeMakeWithEpoch(1,2,3);
        let earlier = CMTimeMakeWithEpoch(100,1,2);
        assert_eq!(CMTimeCompare(later,earlier),1);
        assert_eq!(CMTimeCompare(CMTimeMake(1,2),CMTimeMake(30,60)),0);
    }
}
#[test]
fn finite_special_values_and_rounding_follow_coremedia() {
    unsafe {
        assert_eq!(CMTimeGetSeconds(CMTimeMakeWithSeconds(1.25,600)),1.25);
        assert_eq!(CMTimeMake(1,0).flags & 1,0);
        let invalid=Time { value:0,timescale:0,flags:0,epoch:0 };
        assert!(CMTimeGetSeconds(invalid).is_nan());
        for (flags,expected) in [(5,f64::INFINITY),(9,f64::NEG_INFINITY)] {
            assert_eq!(CMTimeGetSeconds(Time { flags,..invalid }),expected);
        }
        assert!(CMTimeGetSeconds(Time { flags:17,..invalid }).is_nan());
        let rounded=CMTimeConvertScale(CMTimeMake(1,3),10,1);
        assert_eq!(rounded.value,3);
        assert_ne!(rounded.flags & 2,0);
        assert_eq!(CMTimeGetSeconds(CMTimeAdd(CMTimeMake(1,2),CMTimeMake(1,4))),0.75);
        assert_eq!(CMTimeGetSeconds(CMTimeAbsoluteValue(CMTimeMake(-1,2))),0.5);
        assert_eq!(CMTimeGetSeconds(CMTimeSubtract(CMTimeMake(1,1),CMTimeMake(1,4))),0.75);
        assert_eq!(CMTimeGetSeconds(CMTimeMultiply(CMTimeMake(1,2),3)),1.5);
        assert_eq!(CMTimeGetSeconds(CMTimeMultiplyByFloat64(CMTimeMake(1,2),3.0)),1.5);
        assert_eq!(CMTimeGetSeconds(CMTimeMinimum(CMTimeMake(1,2),CMTimeMake(1,4))),0.25);
        assert_eq!(CMTimeGetSeconds(CMTimeMaximum(CMTimeMake(1,2),CMTimeMake(1,4))),0.5);
    }
}
#[test]
fn time_range_is_half_open_and_composes() {
    unsafe {
        let range=CMTimeRangeMake(CMTimeMake(1,1),CMTimeMake(2,1));
        assert_eq!(CMTimeRangeContainsTime(range,CMTimeMake(1,1)),1);
        assert_eq!(CMTimeRangeContainsTime(range,CMTimeMake(3,1)),0);
        assert_eq!(CMTimeGetSeconds(CMTimeRangeGetEnd(range)),3.0);
        let b=CMTimeRangeMake(CMTimeMake(2,1),CMTimeMake(2,1));
        let common=CMTimeRangeGetIntersection(range,b);
        assert_eq!(CMTimeGetSeconds(common.start),2.0);
        assert_eq!(CMTimeGetSeconds(common.duration),1.0);
        assert_eq!(CMTimeRangeContainsTimeRange(range,common),1);
        assert_eq!(CMTimeRangeEqual(range,range),1);
        let union=CMTimeRangeGetUnion(range,b);
        assert_eq!(CMTimeGetSeconds(union.start),1.0);
        assert_eq!(CMTimeGetSeconds(union.duration),3.0);
    }
}
