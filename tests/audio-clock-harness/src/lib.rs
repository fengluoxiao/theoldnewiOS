#[path = "../../../runtime/src/frameworks/audio_toolbox/audio_queue/oldnewios_timeline/clock.rs"]
pub mod clock;
#[cfg(test)]
mod tests {
    use super::clock::QueueClock;
    #[test]
    fn processed_buffers_and_current_offset_share_one_sample_timeline() {
        let mut clock = QueueClock::default();
        clock.enqueue(100);
        clock.enqueue(200);
        assert_eq!(clock.output(50, 0, false), 50.0);
        clock.complete();
        assert_eq!(clock.output(30, 0, false), 130.0);
        assert_eq!(clock.output(0, 0, false), 130.0);
    }
    #[test]
    fn natural_end_does_not_reset_position_or_double_count_completed_buffers() {
        let mut clock = QueueClock::default();
        clock.enqueue(100);
        clock.enqueue(200);
        assert_eq!(clock.output(0, 2, true), 300.0);
        clock.complete();
        clock.complete();
        assert_eq!(clock.output(0, 0, true), 300.0);
    }
    #[test]
    fn pause_freezes_sample_time_and_reset_starts_a_new_discontinuity_generation() {
        let mut clock = QueueClock::default();
        clock.enqueue(100);
        assert_eq!(clock.output(50, 0, false), 50.0);
        assert_eq!(clock.output(50, 0, false), 50.0);
        clock.reset();
        assert_eq!(clock.generation, 1);
        assert_eq!(clock.output(0, 0, false), 0.0);
        clock.enqueue(120);
        assert_eq!(clock.output(20, 0, false), 20.0);
    }
    #[test]
    fn input_queue_uses_capture_frames_and_large_counts_keep_full_precision() {
        let mut clock = QueueClock::default();
        let frames = (1u64 << 40) + 123;
        assert_eq!(clock.input(frames), frames as f64);
        assert_eq!(clock.input(2), frames as f64);
        clock.reset();
        assert_eq!(clock.input(2), 2.0);
    }
}
