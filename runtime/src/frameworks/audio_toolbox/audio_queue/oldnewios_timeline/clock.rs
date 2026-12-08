/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Playback sample accounting, independent of the host sample rate and clock.
use std::collections::VecDeque;
#[derive(Default)]
pub struct QueueClock {
    queued: VecDeque<u64>,
    completed: u64,
    last: u64,
    pub generation: u64,
}
impl QueueClock {
    pub fn enqueue(&mut self, frames: u64) {
        self.queued.push_back(frames);
    }
    pub fn complete(&mut self) {
        self.completed = self
            .completed
            .saturating_add(self.queued.pop_front().unwrap_or(0));
    }
    pub fn output(&mut self, offset: u64, processed: usize, stopped: bool) -> f64 {
        // OpenAL resets SAMPLE_OFFSET at natural end of a source. Processed
        // buffers still attached to that source retain the exact final length.
        let pending = if stopped {
            self.queued.iter().take(processed).copied().sum()
        } else {
            offset
        };
        self.last = self.last.max(self.completed.saturating_add(pending));
        self.last as f64
    }
    pub fn input(&mut self, frames: u64) -> f64 {
        self.last = self.last.max(frames);
        self.last as f64
    }
    pub fn reset(&mut self) {
        self.queued.clear();
        self.completed = 0;
        self.last = 0;
        self.generation = self.generation.wrapping_add(1);
    }
}
