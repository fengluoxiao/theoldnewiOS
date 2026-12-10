//! Skip missed timer firings without drifting or delivering catch-up bursts.
use std::time::{Duration, Instant};

pub(super) fn next_deadline(due: Instant, now: Instant, interval: Duration) -> Option<Instant> {
    if interval.is_zero() {
        return None;
    }
    if due > now {
        return Some(due);
    }
    let steps = now.duration_since(due).as_nanos() / interval.as_nanos() + 1;
    let nanos = interval.as_nanos().checked_mul(steps)?;
    let advance = Duration::new(
        (nanos / 1_000_000_000).try_into().ok()?,
        (nanos % 1_000_000_000) as u32,
    );
    due.checked_add(advance)
}
