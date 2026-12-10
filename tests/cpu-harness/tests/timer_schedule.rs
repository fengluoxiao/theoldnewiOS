#[path = "../../../runtime/src/frameworks/foundation/ns_timer/oldnewios_schedule.rs"]
mod schedule;
use std::time::{Duration, Instant};
#[test]
fn missed_deadlines_skip_forward_preserving_the_original_phase() {
    let base = Instant::now();
    let period = Duration::from_nanos(16_666_667);
    for offset in [
        0,
        1,
        16_666_666,
        16_666_667,
        16_666_668,
        100_000_002,
        9_000_000_000_000,
    ] {
        let now = base + Duration::from_nanos(offset);
        let next = schedule::next_deadline(base, now, period).unwrap();
        assert!(next > now);
        assert!(next.duration_since(now) <= period);
        assert_eq!(next.duration_since(base).as_nanos() % period.as_nanos(), 0);
    }
    let future = base + Duration::from_secs(1);
    assert_eq!(schedule::next_deadline(future, base, period), Some(future));
    assert_eq!(schedule::next_deadline(base, base, Duration::ZERO), None);
}
