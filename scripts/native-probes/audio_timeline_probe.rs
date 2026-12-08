//! CI-only AudioQueue ABI checks in the iOS27 host, using exported guest calls.
use crate::frameworks::{audio_toolbox::audio_queue::*, core_audio_types::*};
use crate::{
    abi::{CallFromHost, GuestFunction},
    mem::{ConstPtr, MutPtr, MutVoidPtr},
    Environment,
};

fn function(env: &mut Environment, name: &str) -> GuestFunction {
    env.dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, name)
        .unwrap()
}
pub fn run(env: &mut Environment) {
    let saved_regs = *env.cpu.regs();
    let saved_cpsr = env.cpu.cpsr();
    let format = AudioStreamBasicDescription {
        sample_rate: 44100.0,
        format_id: kAudioFormatLinearPCM,
        format_flags: kAudioFormatFlagIsPacked | kAudioFormatFlagIsSignedInteger,
        bytes_per_packet: 2,
        frames_per_packet: 1,
        bytes_per_frame: 2,
        channels_per_frame: 1,
        bits_per_channel: 16,
        _reserved: 0,
    };
    let format = env.mem.alloc_and_write(format);
    let callback = env.mem.alloc_and_write(0xe12fff1eu32); // ordinary guest BX LR
    let out_queue = env.mem.alloc_and_write(AudioQueueRef::null());
    assert_eq!(
        AudioQueueNewOutput(
            env,
            format.cast_const(),
            GuestFunction::from_addr_with_thumb_bit(callback.to_bits()),
            MutVoidPtr::null(),
            crate::objc::nil,
            crate::objc::nil,
            0,
            out_queue
        ),
        0
    );
    let queue = env.mem.read(out_queue);
    let out_timeline = env.mem.alloc_and_write(AudioQueueTimelineRef::null());
    let create = function(env, "_AudioQueueCreateTimeline");
    let status: i32 = create.call_from_host(env, (queue, out_timeline));
    assert_eq!(status, 0);
    let timeline = env.mem.read(out_timeline);
    assert!(!timeline.is_null());
    let current = function(env, "_AudioQueueGetCurrentTime");
    let raw: MutPtr<u8> = env.mem.alloc(68).cast();
    env.mem.bytes_at_mut(raw, 68).fill(0xa5);
    let output: MutPtr<AudioTimeStamp> = raw.cast();
    let changed: MutPtr<u8> = env.mem.alloc(2).cast();
    env.mem.bytes_at_mut(changed, 2).fill(0xa5);
    let status: i32 = current.call_from_host(env, (queue, timeline, output, changed));
    assert_eq!(status, 0);
    let stamp = env.mem.read(output);
    let (sample, rate, flags) = (stamp.sample_time, stamp.rate_scalar, stamp.flags);
    assert_eq!(sample, 0.0);
    assert_eq!(rate, 1.0);
    assert_eq!(flags, 7);
    assert_eq!(env.mem.bytes_at(raw + 64u32, 4), &[0xa5; 4]);
    assert_eq!(env.mem.bytes_at(changed, 2), &[0, 0xa5]);
    eprintln!("[CI-AUDIO-TEST] timeline creation, timestamp fields and ARM32 output sizes passed");
    let reset = function(env, "_AudioQueueReset");
    let status: i32 = reset.call_from_host(env, (queue,));
    assert_eq!(status, 0);
    let status: i32 = current.call_from_host(env, (queue, timeline, output, changed));
    assert_eq!(status, 0);
    assert_eq!(env.mem.read(changed), 1u8);
    let status: i32 = current.call_from_host(env, (queue, timeline, output, changed));
    assert_eq!(status, 0);
    assert_eq!(env.mem.read(changed), 0u8);
    let dispose = function(env, "_AudioQueueDisposeTimeline");
    let status: i32 = dispose.call_from_host(env, (queue, timeline));
    assert_eq!(status, 0);
    let status: i32 = current.call_from_host(env, (queue, timeline, output, changed));
    assert_ne!(status, 0);
    assert_eq!(AudioQueueDispose(env, queue, true), 0);
    for pointer in [
        format.cast::<std::ffi::c_void>(),
        callback.cast(),
        out_queue.cast(),
        out_timeline.cast(),
        raw.cast(),
        changed.cast(),
    ] {
        env.mem.free(pointer);
    }
    env.cpu.regs_mut().copy_from_slice(&saved_regs);
    env.cpu.set_cpsr(saved_cpsr);
    eprintln!("[CI-AUDIO-TEST] reset discontinuity and disposed-handle validation passed");
}
