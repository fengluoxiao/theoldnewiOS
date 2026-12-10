//! URL request snapshots, callback scheduling, cancellation and block lifetime.
use crate::{
    dyld::HostFunction,
    frameworks::foundation::{
        ns_operation,
        ns_string::{from_rust_string, to_rust_string},
    },
    mem::ConstVoidPtr,
    objc::{id, msg, msg_class, nil, objc_classes, release, ClassExports},
    Environment,
};
use std::{
    sync::atomic::{AtomicU32, Ordering::SeqCst},
    time::{Duration, Instant},
};
static QUEUE: AtomicU32 = AtomicU32::new(0);
static DELEGATES: AtomicU32 = AtomicU32::new(0);
static BLOCKS: AtomicU32 = AtomicU32::new(0);
fn check_queue(env: &mut Environment) {
    let current: id = msg_class![env; NSOperationQueue currentQueue];
    assert_eq!(current.to_bits(), QUEUE.load(SeqCst));
}
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation OldNewiOSConnectionDelegate: NSObject
- (())connection:(id)connection didFailWithError:(id)error {
    check_queue(env);
    assert_ne!(error, nil);
    let code: i32 = msg![env; error code];
    assert_eq!(code, -1009);
    let request: id = msg![env; connection originalRequest];
    assert_ne!(request, nil);
    // A delegate may cancel during delivery.
    () = msg![env; connection cancel];
    DELEGATES.fetch_add(1, SeqCst);
}
@end
};
fn completion(env: &mut Environment, block: ConstVoidPtr, response: id, data: id, error: id) {
    check_queue(env);
    assert_eq!(response, nil);
    assert_eq!(data, nil);
    assert_ne!(error, nil);
    let cookie: u32 = env.mem.read(block.cast::<u32>() + 5);
    assert_eq!(
        cookie, 0x7182abcd,
        "completion must own its copied stack capture"
    );
    BLOCKS.fetch_add(1, SeqCst);
}
fn drain(env: &mut Environment, queue: id) {
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        ns_operation::pump(env);
        let count: u32 = msg![env; queue operationCount];
        if count == 0 {
            break;
        }
        assert!(
            Instant::now() < deadline,
            "connection callback queue did not drain"
        );
        env.sleep(Duration::from_millis(2));
    }
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let text = from_rust_string(env, "https://example.invalid/request".into());
    let url: id = msg_class![env; NSURL URLWithString:text];
    let request: id = msg_class![env; NSMutableURLRequest alloc];
    let request: id = msg![env; request initWithURL:url];
    let before = from_rust_string(env, "before".into());
    let after = from_rust_string(env, "after".into());
    let header = from_rust_string(env, "X-CI-Snapshot".into());
    () = msg![env; request setValue:before forHTTPHeaderField:header];
    let delegate: id = msg_class![env; OldNewiOSConnectionDelegate new];
    let connection: id = msg_class![env; NSURLConnection alloc];
    let connection: id =
        msg![env; connection initWithRequest:request delegate:delegate startImmediately:false];
    let snapshot: id = msg![env; connection originalRequest];
    assert_ne!(snapshot, request);
    () = msg![env; request setValue:after forHTTPHeaderField:header];
    let value: id = msg![env; snapshot valueForHTTPHeaderField:header];
    assert_eq!(to_rust_string(env, value), "before");
    let queue: id = msg_class![env; NSOperationQueue new];
    () = msg![env; queue setSuspended:true];
    QUEUE.store(queue.to_bits(), SeqCst);
    () = msg![env; connection setDelegateQueue:queue];
    let stored: id = msg![env; connection delegateQueue];
    assert_eq!(stored, queue);
    () = msg![env; connection start];
    assert_eq!(DELEGATES.load(SeqCst), 0);
    () = msg![env; queue setSuspended:false];
    drain(env, queue);
    assert_eq!(DELEGATES.load(SeqCst), 1);
    release(env, connection);
    // Cancel a queued callback before it can run.
    () = msg![env; queue setSuspended:true];
    let connection: id = msg_class![env; NSURLConnection alloc];
    let connection: id =
        msg![env; connection initWithRequest:request delegate:delegate startImmediately:false];
    () = msg![env; connection setDelegateQueue:queue];
    () = msg![env; connection start];
    () = msg![env; connection cancel];
    release(env, connection);
    () = msg![env; queue setSuspended:false];
    drain(env, queue);
    assert_eq!(DELEGATES.load(SeqCst), 1);
    // Test both the actual main queue and an actual worker queue.
    let main: id = msg_class![env; NSOperationQueue mainQueue];
    for destination in [main, queue] {
        QUEUE.store(destination.to_bits(), SeqCst);
        () = msg![env; destination setSuspended:true];
        let descriptor = env.mem.alloc(8).cast::<u32>();
        env.mem.write(descriptor, 0u32);
        env.mem.write(descriptor + 1, 24u32);
        let class = env.objc.get_known_class("__NSStackBlock", &mut env.mem);
        let host: HostFunction = &(completion as fn(&mut Environment, ConstVoidPtr, id, id, id));
        let function = env
            .dyld
            .create_guest_function(&mut env.mem, "__CIURLCompletion", host);
        let literal = env.mem.alloc(24).cast::<u32>();
        for (i, word) in [
            class.to_bits(),
            0,
            0,
            function.addr_with_thumb_bit(),
            descriptor.to_bits(),
            0x7182abcd,
        ]
        .into_iter()
        .enumerate()
        {
            env.mem.write(literal + i as u32, word);
        }
        let handler = literal.cast_void();
        let expected = BLOCKS.load(SeqCst);
        () = msg_class![env; NSURLConnection sendAsynchronousRequest:request queue:destination completionHandler:handler];
        assert_eq!(
            BLOCKS.load(SeqCst),
            expected,
            "asynchronous completion ran inline"
        );
        env.mem.write(literal + 5, 0u32);
        env.mem.free(literal.cast());
        () = msg![env; destination setSuspended:false];
        drain(env, destination);
        assert_eq!(BLOCKS.load(SeqCst), expected + 1);
        env.mem.free(descriptor.cast());
    }
    for object in [queue, delegate, request, text, before, after, header] {
        release(env, object);
    }
    release(env, pool);
    *env.cpu.regs_mut() = regs;
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-CONNECTION-QUEUE-TEST] passed snapshot; deferred main/worker blocks; stack capture; delegate queue; cancellation");
}
