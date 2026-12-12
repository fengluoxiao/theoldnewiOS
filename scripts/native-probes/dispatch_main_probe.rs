//! Main dispatch must transfer execution, not only report a logical queue.
use crate::{
    dyld::HostFunction,
    frameworks::foundation::ns_operation,
    mem::{ConstVoidPtr, Mem, MutVoidPtr},
    objc::{id, msg, msg_class, release, retain},
    Environment,
};
use std::{
    sync::atomic::{AtomicU32, Ordering::SeqCst},
    time::{Duration, Instant},
};
static BLOCKS: AtomicU32 = AtomicU32::new(0);
static FUNCTIONS: AtomicU32 = AtomicU32::new(0);
static COPIES: AtomicU32 = AtomicU32::new(0);
static DISPOSES: AtomicU32 = AtomicU32::new(0);
static WORKER_DONE: AtomicU32 = AtomicU32::new(0);
static FUNCTION: AtomicU32 = AtomicU32::new(0);
static BLOCK_FUNCTION: AtomicU32 = AtomicU32::new(0);
static DESCRIPTOR: AtomicU32 = AtomicU32::new(0);
fn call(env: &mut Environment, name: &str, words: &[u32]) -> u32 {
    let proc = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, name)
        .unwrap();
    for (i, &word) in words.iter().enumerate() {
        env.cpu.regs_mut()[i] = word;
    }
    proc.call_without_pushing_stack_frame(env);
    env.cpu.regs()[0]
}
fn check_main(env: &mut Environment) {
    assert_eq!(env.current_thread, 0);
    assert_eq!(
        call(env, "_dispatch_get_current_queue", &[]),
        call(env, "_dispatch_get_main_queue", &[])
    );
    let main: id = msg_class![env; NSOperationQueue mainQueue];
    let current: id = msg_class![env; NSOperationQueue currentQueue];
    assert_eq!(current, main);
    // This context was made current only on guest thread zero. The old
    // inline-on-worker implementation cannot allocate a native GL name here.
    let name = env.mem.alloc_and_write(0u32);
    call(env, "_glGenTextures", &[1, name.to_bits()]);
    let texture: u32 = env.mem.read(name);
    assert_ne!(texture, 0);
    call(env, "_glDeleteTextures", &[1, name.to_bits()]);
    env.mem.free(name.cast());
}
fn block_callback(env: &mut Environment, block: ConstVoidPtr) {
    check_main(env);
    let captured: u32 = env.mem.read(block.cast::<u32>() + 5);
    assert_eq!(captured, 0x1234abcd);
    BLOCKS.fetch_add(1, SeqCst);
}
fn function_callback(env: &mut Environment, context: MutVoidPtr) {
    check_main(env);
    assert!(matches!(context.to_bits(), 0x123 | 0x456));
    FUNCTIONS.fetch_add(1, SeqCst);
}
fn copied(_env: &mut Environment, _dest: MutVoidPtr, _source: ConstVoidPtr) {
    COPIES.fetch_add(1, SeqCst);
}
fn disposed(_env: &mut Environment, _block: ConstVoidPtr) {
    DISPOSES.fetch_add(1, SeqCst);
}
fn block(env: &mut Environment) -> MutVoidPtr {
    let stack_class = env.objc.get_known_class("__NSStackBlock", &mut env.mem);
    // isa, flags, reserved, invoke, descriptor, followed by one capture.
    let block = env.mem.alloc(24).cast::<u32>();
    for (i, value) in [
        stack_class.to_bits(),
        1 << 25,
        0,
        BLOCK_FUNCTION.load(SeqCst),
        DESCRIPTOR.load(SeqCst),
        0x1234abcd,
    ]
    .into_iter()
    .enumerate()
    {
        env.mem.write(block + i as u32, value);
    }
    block.cast()
}
fn worker(env: &mut Environment, _data: MutVoidPtr) -> MutVoidPtr {
    assert_ne!(env.current_thread, 0);
    let main = call(env, "_dispatch_get_main_queue", &[]);
    call(
        env,
        "_dispatch_sync_f",
        &[main, 0x456, FUNCTION.load(SeqCst)],
    );
    assert_eq!(FUNCTIONS.load(SeqCst), 2);
    let block = block(env);
    call(env, "_dispatch_sync", &[main, block.to_bits()]);
    env.mem.free(block);
    assert_eq!(BLOCKS.load(SeqCst), 2);
    WORKER_DONE.store(1, SeqCst);
    MutVoidPtr::null()
}
fn linked_main_queue(env: &mut Environment) -> u32 {
    use crate::mach_o::{DyldIndirectSymbolInfo, MachO, Section, SectionType};
    let page = env.mem.alloc(4096);
    let address = page.to_bits();
    for i in 0..6 {
        env.mem.write((page + i * 4).cast::<u32>(), 0u32);
    }
    let names = ["__dispatch_main_q", "__dispatch_queue_main"];
    let image = MachO {
        name: "DispatchMainDataImportABI".into(),
        dynamic_libraries: vec![],
        sections: vec![Section {
            name: "__nl_symbol_ptr".into(),
            addr: address + 16,
            size: 8,
            type_: SectionType::NonLazySymbolPointers,
            dyld_indirect_symbol_info: Some(DyldIndirectSymbolInfo {
                entry_size: 4,
                indirect_undef_symbols: names.iter().map(|s| Some((*s).to_owned())).collect(),
            }),
        }],
        exported_symbols: Default::default(),
        dynamic_exports: Default::default(),
        external_relocations: names
            .iter()
            .enumerate()
            .map(|(i, s)| (address + i as u32 * 4, (*s).to_owned()))
            .collect(),
        entry_point_pc: None,
        entry_point_is_lc_main: false,
        last_segment_end: address + 4096,
        text_base: address,
    };
    let index = env.bins.len();
    env.bins.push(image);
    crate::dyld::ci_prepare_integer_import(env, index);
    crate::dyld::Dyld::do_late_linking(env);
    let main = call(env, "_dispatch_get_main_queue", &[]);
    for offset in [0u32, 4, 16, 20] {
        let linked: u32 = env.mem.read((page + offset).cast());
        assert_eq!(
            linked, main,
            "main queue data imports must retain scheduling identity on both linker paths"
        );
    }
    env.bins.pop();
    env.mem.free(page);
    main
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let old: id = msg_class![env; EAGLContext currentContext];
    retain(env, old);
    let context: id = msg_class![env; EAGLContext alloc];
    let context: id = msg![env; context initWithAPI:2u32];
    let ok: bool = msg_class![env; EAGLContext setCurrentContext:context];
    assert!(ok);
    let host: HostFunction = &(block_callback as fn(&mut Environment, ConstVoidPtr));
    let entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_MainBlock", host);
    BLOCK_FUNCTION.store(entry.addr_with_thumb_bit(), SeqCst);
    let host: HostFunction = &(function_callback as fn(&mut Environment, MutVoidPtr));
    let entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_MainFunction", host);
    FUNCTION.store(entry.addr_with_thumb_bit(), SeqCst);
    let host: HostFunction = &(copied as fn(&mut Environment, MutVoidPtr, ConstVoidPtr));
    let copy = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_MainBlockCopy", host);
    let host: HostFunction = &(disposed as fn(&mut Environment, ConstVoidPtr));
    let dispose = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_MainBlockDispose", host);
    let descriptor = env.mem.alloc(16).cast::<u32>();
    for (i, value) in [
        0,
        24,
        copy.addr_with_thumb_bit(),
        dispose.addr_with_thumb_bit(),
    ]
    .into_iter()
    .enumerate()
    {
        env.mem.write(descriptor + i as u32, value);
    }
    DESCRIPTOR.store(descriptor.to_bits(), SeqCst);
    let main = linked_main_queue(env);
    let public: id = msg_class![env; NSOperationQueue mainQueue];
    let before: u32 = msg![env; public operationCount];
    let literal = block(env);
    call(env, "_dispatch_async", &[main, literal.to_bits()]);
    assert_eq!(
        BLOCKS.load(SeqCst),
        0,
        "dispatch_async main must defer execution"
    );
    assert_eq!(
        COPIES.load(SeqCst),
        1,
        "copy a stack block before returning"
    );
    env.mem.write(literal.cast::<u32>() + 5, 0u32);
    env.mem.free(literal);
    call(
        env,
        "_dispatch_async_f",
        &[main, 0x123, FUNCTION.load(SeqCst)],
    );
    assert_eq!(FUNCTIONS.load(SeqCst), 0);
    let after: u32 = msg![env; public operationCount];
    assert_eq!(
        before, after,
        "GCD jobs are not NSOperationQueue.mainQueue members"
    );
    ns_operation::pump(env);
    assert_eq!(BLOCKS.load(SeqCst), 1);
    assert_eq!(FUNCTIONS.load(SeqCst), 1);
    let host: HostFunction = &(worker as fn(&mut Environment, MutVoidPtr) -> MutVoidPtr);
    let entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__CI_MainSyncWorker", host);
    env.new_thread(
        entry,
        MutVoidPtr::null(),
        Mem::SECONDARY_THREAD_DEFAULT_STACK_SIZE,
    );
    let deadline = Instant::now() + Duration::from_secs(20);
    while WORKER_DONE.load(SeqCst) == 0 {
        ns_operation::pump(env);
        assert!(
            Instant::now() < deadline,
            "main dispatch transfer did not complete"
        );
        env.sleep(Duration::from_millis(2));
    }
    assert_eq!(COPIES.load(SeqCst), 2);
    assert_eq!(DISPOSES.load(SeqCst), 2);
    let _: bool = msg_class![env; EAGLContext setCurrentContext:old];
    release(env, context);
    release(env, old);
    env.mem.free(descriptor.cast());
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-DISPATCH-MAIN-TEST] native iOS27 deferred async block/function callbacks, copied stack captures and disposal, isolated public operation queue, worker synchronous block/function main-thread transfer and actual main-context GL texture creation passed");
}
