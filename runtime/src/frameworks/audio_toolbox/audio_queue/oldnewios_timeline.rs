/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! AudioQueue timelines backed by the actual playback/capture sample positions.
use super::*;
mod clock;
pub(super) use clock::QueueClock;

// OpenAL 1.1 constants from the pinned vendor/openal-soft/include/AL/al.h.
// The inherited wrapper does not expose these buffer/position queries.
const AL_SAMPLE_OFFSET: al::al_types::ALenum = 0x1025;
const AL_BITS: al::al_types::ALenum = 0x2002;
const AL_CHANNELS: al::al_types::ALenum = 0x2003;
const AL_SIZE: al::al_types::ALenum = 0x2004;

#[repr(C, packed)]
pub struct OpaqueAudioQueueTimeline {
    _tag: u8,
}
unsafe impl SafeRead for OpaqueAudioQueueTimeline {}
pub type AudioQueueTimelineRef = MutPtr<OpaqueAudioQueueTimeline>;
pub(super) struct Timeline {
    queue: AudioQueueRef,
    generation: u64,
}

pub(super) fn buffer_frames(context: &OpenAL<'_>, buffer: ALuint) -> u64 {
    let (mut bytes, mut bits, mut channels) = (0, 0, 0);
    unsafe {
        context.GetBufferi(buffer, AL_SIZE, &mut bytes);
        context.GetBufferi(buffer, AL_BITS, &mut bits);
        context.GetBufferi(buffer, AL_CHANNELS, &mut channels);
        assert_eq!(context.GetError(), 0);
    }
    if bits <= 0 || channels <= 0 {
        return 0;
    }
    bytes.max(0) as u64 * 8 / (bits as u64 * channels as u64)
}

pub fn AudioQueueCreateTimeline(
    env: &mut Environment,
    queue: AudioQueueRef,
    output: MutPtr<AudioQueueTimelineRef>,
) -> OSStatus {
    if output.is_null() {
        return -50;
    }
    let Some(generation) = State::get(&mut env.framework_state)
        .audio_queues
        .get(&queue)
        .map(|q| q.clock.generation)
    else {
        env.mem.write(output, AudioQueueTimelineRef::null());
        return -50;
    };
    let handle = env
        .mem
        .alloc_and_write(OpaqueAudioQueueTimeline { _tag: 0 });
    State::get(&mut env.framework_state)
        .timelines
        .insert(handle, Timeline { queue, generation });
    env.mem.write(output, handle);
    0
}

pub fn AudioQueueDisposeTimeline(
    env: &mut Environment,
    queue: AudioQueueRef,
    timeline: AudioQueueTimelineRef,
) -> OSStatus {
    let state = State::get(&mut env.framework_state);
    if state
        .timelines
        .get(&timeline)
        .is_none_or(|t| t.queue != queue)
    {
        return -50;
    }
    state.timelines.remove(&timeline);
    env.mem.free(timeline.cast());
    0
}

pub fn AudioQueueGetCurrentTime(
    env: &mut Environment,
    queue: AudioQueueRef,
    timeline: AudioQueueTimelineRef,
    output: MutPtr<AudioTimeStamp>,
    discontinuity: MutPtr<u8>,
) -> OSStatus {
    if output.is_null() {
        return -50;
    }
    let (state, context) =
        State::get_with_context(&mut env.framework_state, &mut env.openal_manager);
    let previous = if timeline.is_null() {
        None
    } else {
        let Some(record) = state.timelines.get(&timeline).filter(|t| t.queue == queue) else {
            return -50;
        };
        Some(record.generation)
    };
    let Some(host) = state.audio_queues.get_mut(&queue) else {
        return -50;
    };
    let sample = if host.is_input {
        host.clock.input(host.input_frames_consumed)
    } else if let Some(source) = host.al_source {
        let (mut offset, mut processed, mut status) = (0, 0, 0);
        unsafe {
            context.GetSourcei(source, AL_SAMPLE_OFFSET, &mut offset);
            context.GetSourcei(source, al::AL_BUFFERS_PROCESSED, &mut processed);
            context.GetSourcei(source, al::AL_SOURCE_STATE, &mut status);
            if context.GetError() != 0 {
                return -50;
            }
        }
        host.clock.output(
            offset.max(0) as u64,
            processed.max(0) as usize,
            status == al::AL_STOPPED as i32,
        )
    } else {
        host.clock.output(0, 0, false)
    };
    let generation = host.clock.generation;
    if let Some(record) = state.timelines.get_mut(&timeline) {
        record.generation = generation;
    }
    let timestamp = AudioTimeStamp {
        sample_time: sample,
        host_time: env.startup_time.elapsed().as_nanos() as u64,
        rate_scalar: 1.0,
        world_clock_type: 0,
        SMPTE_time: SMPTETime {
            subframes: 0,
            subframe_divisor: 0,
            counter: 0,
            type_: 0,
            flags: 0,
            hours: 0,
            minutes: 0,
            seconds: 0,
            frames: 0,
        },
        flags: (1 << 0) | (1 << 1) | (1 << 2),
        _reserved: 0,
    };
    env.mem.write(output, timestamp);
    if !discontinuity.is_null() {
        env.mem.write(
            discontinuity,
            u8::from(previous.is_some_and(|old| old != generation)),
        );
    }
    0
}

pub(super) fn dispose_queue(env: &mut Environment, queue: AudioQueueRef) {
    let state = State::get(&mut env.framework_state);
    let handles: Vec<_> = state
        .timelines
        .iter()
        .filter_map(|(handle, t)| (t.queue == queue).then_some(*handle))
        .collect();
    for handle in handles {
        state.timelines.remove(&handle);
        env.mem.free(handle.cast());
    }
}
