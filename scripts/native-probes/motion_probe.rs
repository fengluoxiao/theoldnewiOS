//! Synthetic samples exercise the production ARM32 callbacks on iOS27.
//! This verifies ABI/queue delivery, not physical sensor availability or tilt.
use crate::{
    cpu::Cpu,
    dyld::HostFunction,
    frameworks::{
        core_motion::{handlers, native},
        foundation::ns_operation,
    },
    objc::{id, msg, msg_class, nil, release},
    Environment,
};
use std::{
    sync::atomic::{AtomicU32, Ordering::SeqCst},
    time::{Duration, Instant},
};
static COUNTS: [AtomicU32; 3] = [AtomicU32::new(0), AtomicU32::new(0), AtomicU32::new(0)];
static QUEUE: AtomicU32 = AtomicU32::new(0);
static MAIN: AtomicU32 = AtomicU32::new(1);
fn callback(env: &mut Environment, block: id, data: id, error: id) {
    assert!(data != nil && error == nil);
    let kind: u32 = env.mem.read(block.cast::<u32>() + 5);
    assert!(kind < 3, "registration must copy a stack block's captures");
    let queue: id = msg_class![env; NSOperationQueue currentQueue];
    assert_eq!(queue.to_bits(), QUEUE.load(SeqCst));
    assert_eq!(u32::from(env.current_thread == 0), MAIN.load(SeqCst));
    let x: f64 = match kind {
        0 => msg![env; data _accelerationX],
        1 => msg![env; data _rotationRateX],
        _ => msg![env; data _gravityX],
    };
    assert_eq!(x, [0.25, 0.75, -0.5][kind as usize]);
    let timestamp: f64 = msg![env; data timestamp];
    assert!(timestamp >= 100.0);
    COUNTS[kind as usize].fetch_add(1, SeqCst);
}
fn block(env: &mut Environment, kind: u32) -> id {
    let class = env.objc.get_known_class("__NSStackBlock", &mut env.mem);
    let descriptor = env.mem.alloc(8).cast::<u32>();
    env.mem.write(descriptor, 0u32);
    env.mem.write(descriptor + 1, 24u32);
    let function: HostFunction = &(callback as fn(&mut Environment, id, id, id));
    let function = env
        .dyld
        .create_guest_function(&mut env.mem, "__CIMotionCallback", function);
    let block = env.mem.alloc(24).cast::<u32>();
    for (i, word) in [
        class.to_bits(),
        0,
        0,
        function.addr_with_thumb_bit(),
        descriptor.to_bits(),
        kind,
    ]
    .into_iter()
    .enumerate()
    {
        env.mem.write(block + i as u32, word);
    }
    block.cast()
}
fn start(env: &mut Environment, manager: id, queue: id, kind: u32) {
    let block = block(env, kind);
    match kind {
        0 => {
            () = msg![env; manager startAccelerometerUpdatesToQueue:queue withHandler:block];
        }
        1 => {
            () = msg![env; manager startGyroUpdatesToQueue:queue withHandler:block];
        }
        _ => {
            () = msg![env; manager startDeviceMotionUpdatesToQueue:queue withHandler:block];
        }
    }
    env.mem.write(block.cast::<u32>() + 5, 99u32);
}
fn sample(timestamp: f64) -> native::Sample {
    let mut sample = native::Sample {
        flags: 7 << 8,
        values: [0.0; 34],
    };
    for index in [0, 4, 8] {
        sample.values[index] = timestamp;
    }
    sample.values[1] = 0.25;
    sample.values[5] = 0.75;
    sample.values[9] = -0.5;
    sample.values[24] = 1.0;
    for index in [25, 29, 33] {
        sample.values[index] = 1.0;
    }
    sample
}
fn due(env: &mut Environment, manager: id) {
    () = msg![env; manager setAccelerometerUpdateInterval:(0.005f64)];
    () = msg![env; manager setGyroUpdateInterval:(0.005f64)];
    () = msg![env; manager setDeviceMotionUpdateInterval:(0.005f64)];
}
pub fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let queue: id = msg_class![env; NSOperationQueue mainQueue];
    QUEUE.store(queue.to_bits(), SeqCst);
    MAIN.store(1, SeqCst);
    for count in &COUNTS {
        count.store(0, SeqCst);
    }
    let manager: id = msg_class![env; CMMotionManager new];
    for kind in 0..3 {
        start(env, manager, queue, kind);
    }
    due(env, manager);
    handlers::pump_sample(env, sample(100.0));
    for _ in 0..3 {
        ns_operation::pump(env);
    }
    for count in &COUNTS {
        assert_eq!(count.load(SeqCst), 1);
    }
    // One reading is never repeatedly delivered while its timestamp is unchanged.
    due(env, manager);
    handlers::pump_sample(env, sample(100.0));
    ns_operation::pump(env);
    for count in &COUNTS {
        assert_eq!(count.load(SeqCst), 1);
    }
    // Stop invalidates already queued deliveries, without modifying user data.
    () = msg![env; queue setSuspended:true];
    due(env, manager);
    handlers::pump_sample(env, sample(101.0));
    () = msg![env; manager stopAccelerometerUpdates];
    () = msg![env; manager stopGyroUpdates];
    () = msg![env; manager stopDeviceMotionUpdates];
    () = msg![env; queue setSuspended:false];
    for _ in 0..3 {
        ns_operation::pump(env);
    }
    for count in &COUNTS {
        assert_eq!(count.load(SeqCst), 1);
    }
    let queue: id = msg_class![env; NSOperationQueue new];
    QUEUE.store(queue.to_bits(), SeqCst);
    MAIN.store(0, SeqCst);
    start(env, manager, queue, 0);
    due(env, manager);
    handlers::pump_sample(env, sample(102.0));
    let began = Instant::now();
    while COUNTS[0].load(SeqCst) != 2 {
        assert!(
            began.elapsed() < Duration::from_secs(3),
            "background motion callback timed out"
        );
        env.sleep(Duration::from_millis(2));
    }
    () = msg![env; manager stopAccelerometerUpdates];
    () = msg![env; queue waitUntilAllOperationsAreFinished];
    release(env, manager);
    release(env, queue);
    release(env, pool);
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-MOTION-TEST] native iOS27 synthetic samples, copied ARM32 handlers, requested main/background queues, timestamps, deduplication and stop cancellation passed; hardware tilt untested");
}
