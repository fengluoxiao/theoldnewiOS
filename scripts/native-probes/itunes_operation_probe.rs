// Native operation lifecycle evidence, not a successful private store request.
static CI_IS_NOTICES: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static CI_IS_COMPLETIONS: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static CI_IS_MAIN: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
pub(super) const CI_CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation OldNewiOSStoreOperationDelegate:NSObject
    - (())operationWillStart:(id)_operation{assert_eq!(env.current_thread==0,CI_IS_MAIN.load(std::sync::atomic::Ordering::SeqCst));CI_IS_NOTICES.fetch_add(1,std::sync::atomic::Ordering::SeqCst);}
    - (())operation:(id)_operation failedWithError:(id)failure{assert_ne!(failure,nil);assert_eq!(env.current_thread==0,CI_IS_MAIN.load(std::sync::atomic::Ordering::SeqCst));CI_IS_NOTICES.fetch_add(1,std::sync::atomic::Ordering::SeqCst);}
    @end
};
fn ci_is_completion(env: &mut Environment, block: crate::mem::ConstVoidPtr) {
    assert_eq!(env.mem.read(block.cast::<u32>() + 5), 0x9321f17cu32);
    let slot = env.mem.read(block.cast::<u32>() + 6);
    let operation = env.mem.read(crate::mem::MutPtr::<id>::from_bits(slot));
    assert_ne!(operation, nil, "operation expired before completion");
    let finished: bool = msg![env;operation isFinished];
    assert!(finished);
    let success: bool = msg![env;operation success];
    assert!(!success);
    let failure: id = msg![env;operation error];
    assert_ne!(failure, nil);
    let code: i32 = msg![env;failure code];
    assert_eq!(code, -1009);
    let bag: id = msg![env;operation URLBag];
    assert_eq!(bag, nil);
    CI_IS_COMPLETIONS.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
}
pub(crate) fn ci_verify_itunes_operations(env: &mut Environment) {
    use std::{
        sync::atomic::Ordering::SeqCst,
        time::{Duration, Instant},
    };
    let saved = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let queue: id = msg_class![env;ISOperationQueue mainQueue];
    let same: id = msg_class![env;ISOperationQueue mainQueue];
    assert_eq!(same, queue);
    let delegate: id = msg_class![env;OldNewiOSStoreOperationDelegate new];
    let context: id = msg_class![env;SSURLBagContext new];
    let class = env.objc.get_known_class("__NSStackBlock", &mut env.mem);
    let descriptor = env.mem.alloc(8).cast::<u32>();
    env.mem.write(descriptor, 0u32);
    env.mem.write(descriptor + 1, 28u32);
    let entry = env.dyld.create_guest_function(
        &mut env.mem,
        "__CIStoreOperationCompletion",
        &(ci_is_completion as fn(&mut Environment, crate::mem::ConstVoidPtr)),
    );
    for on_main in [false, true] {
        CI_IS_MAIN.store(on_main, SeqCst);
        let notices = CI_IS_NOTICES.load(SeqCst);
        let completions = CI_IS_COMPLETIONS.load(SeqCst);
        let scope: id = msg_class![env;NSAutoreleasePool new];
        () = msg![env;queue setSuspended:true];
        let operation: id = msg_class![env;ISLoadURLBagOperation alloc];
        let operation: id = msg![env;operation initWithBagContext:context];
        () = msg![env;operation setDelegate:delegate];
        () = msg![env;operation setShouldMessageMainThread:on_main];
        let weak = env.mem.alloc_and_write(nil);
        crate::objc::weak::objc_initWeak(env, weak, operation);
        let literal = env.mem.alloc(28).cast::<u32>();
        for (i, word) in [
            class.to_bits(),
            0,
            0,
            entry.addr_with_thumb_bit(),
            descriptor.to_bits(),
            0x9321f17c,
            weak.to_bits(),
        ]
        .into_iter()
        .enumerate()
        {
            env.mem.write(literal + i as u32, word);
        }
        let callback: id = literal.cast();
        () = msg![env;operation setCompletionBlock:callback];
        () = msg![env;queue addOperation:operation];
        // The queue is the sole owner once submitted, as in guest ARC callers.
        release(env, operation);
        assert_eq!(CI_IS_NOTICES.load(SeqCst), notices);
        assert_eq!(CI_IS_COMPLETIONS.load(SeqCst), completions);
        env.mem.write(literal + 5, 0u32);
        env.mem.free(literal.cast());
        () = msg![env;queue setSuspended:false];
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            crate::frameworks::foundation::ns_operation::pump(env);
            if CI_IS_NOTICES.load(SeqCst) == notices + 2
                && CI_IS_COMPLETIONS.load(SeqCst) == completions + 1
            {
                break;
            }
            assert!(
                Instant::now() < deadline,
                "private operation did not complete"
            );
            env.sleep(Duration::from_millis(2));
        }
        release(env, scope);
        while env.mem.read(weak) != nil {
            assert!(Instant::now() < deadline, "operation leaked after callback");
            env.sleep(Duration::from_millis(2));
        }
        crate::objc::weak::objc_destroyWeak(env, weak);
        env.mem.free(weak.cast());
    }
    env.mem.free(descriptor.cast());
    release(env, delegate);
    release(env, context);
    release(env, pool);
    env.cpu.regs_mut().copy_from_slice(&saved);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-ITUNES-OPERATION-TEST] native iOS27 real NSOperation scheduling, private queue identity/suspension, copied completion capture, main/worker delegate delivery and finished NSError failure passed; no privileged store success/UI claim");
}
