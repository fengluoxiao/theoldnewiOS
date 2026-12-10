//! Observe completed host swaps without reading pixels or forcing GPU synchronization.
use std::{sync::{Mutex, OnceLock}, time::Instant};

struct Samples {
    last: Instant,
    start: Instant,
    intervals: Vec<u64>,
}

pub(crate) fn presented() {
    static STATE: OnceLock<Mutex<Samples>> = OnceLock::new();
    let now = Instant::now();
    let state = STATE.get_or_init(|| Mutex::new(Samples { last: now, start: now, intervals: Vec::new() }));
    let mut state = state.lock().unwrap();
    let micros = now.saturating_duration_since(state.last).as_micros().min(u64::MAX as u128) as u64;
    state.last = now;
    if micros != 0 { state.intervals.push(micros); }
    let duration = now.saturating_duration_since(state.start);
    if duration.as_secs() < 5 || state.intervals.is_empty() { return; }
    let mut sorted = std::mem::take(&mut state.intervals);
    sorted.sort_unstable();
    let count = sorted.len();
    let p50 = sorted[(count - 1) / 2];
    let p95 = sorted[((count * 95).div_ceil(100) - 1).min(count - 1)];
    let maximum = sorted[count - 1];
    let slow50 = sorted.iter().filter(|&&value| value > 50_000).count();
    let slow100 = sorted.iter().filter(|&&value| value > 100_000).count();
    eprintln!("[FRAME-TIMING] completed_swaps={} wall_ms={} fps={:.2} p50_ms={:.2} p95_ms={:.2} max_ms={:.2} over50ms={} over100ms={}",
        count, duration.as_millis(), count as f64 / duration.as_secs_f64(),
        p50 as f64 / 1000.0, p95 as f64 / 1000.0, maximum as f64 / 1000.0, slow50, slow100);
    state.start = now;
}
