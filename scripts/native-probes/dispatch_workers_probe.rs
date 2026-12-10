//! Async initialization must not reenter its submitter; serial and global queues differ.
use crate::{abi::CallFromHost, dyld::HostFunction, mem::MutVoidPtr, objc::{id,msg_class,release}, Environment};
use std::{sync::{Mutex,atomic::{AtomicU32,Ordering::SeqCst}},time::{Duration,Instant}};
static LOCK:AtomicU32=AtomicU32::new(0);
static INITIALIZED:AtomicU32=AtomicU32::new(0);
static EXPECTED_QUEUE:AtomicU32=AtomicU32::new(0);
static ORDER:Mutex<Vec<u32>>=Mutex::new(Vec::new());
static CONCURRENT:AtomicU32=AtomicU32::new(0);
fn call(env:&mut Environment,name:&str,argument:MutVoidPtr)->i32 {
    let f=env.dyld.create_proc_address(&mut env.mem,&mut env.cpu,name).unwrap();
    f.call_from_host(env,(argument,))
}
fn queue(env:&mut Environment)->u32 {
    let f=env.dyld.create_proc_address(&mut env.mem,&mut env.cpu,"_dispatch_get_current_queue").unwrap();
    let value:MutVoidPtr=f.call_from_host(env,());value.to_bits()
}
fn serial(env:&mut Environment,context:MutVoidPtr) {
    assert_ne!(env.current_thread,0);
    assert_eq!(queue(env),EXPECTED_QUEUE.load(SeqCst));
    let lock=MutVoidPtr::from_bits(LOCK.load(SeqCst));
    assert_eq!(call(env,"_objc_sync_enter",lock),0);
    assert_eq!(INITIALIZED.load(SeqCst),1,"async callback ran inside unfinished initialization");
    ORDER.lock().unwrap().push(context.to_bits());
    assert_eq!(call(env,"_objc_sync_exit",lock),0);
}
fn concurrent(env:&mut Environment,context:MutVoidPtr) {
    assert_ne!(env.current_thread,0);
    assert_eq!(queue(env),3);
    if context.to_bits()==1 {
        CONCURRENT.store(1,SeqCst);
        let deadline=Instant::now()+Duration::from_secs(10);
        while CONCURRENT.load(SeqCst)!=2 {
            assert!(Instant::now()<deadline,"concurrent queue blocked behind its own waiting callback");
            env.sleep(Duration::from_millis(1));
        }
        CONCURRENT.store(3,SeqCst);
    } else {
        let deadline=Instant::now()+Duration::from_secs(10);
        while CONCURRENT.load(SeqCst)==0 {
            assert!(Instant::now()<deadline);env.sleep(Duration::from_millis(1));
        }
        CONCURRENT.store(2,SeqCst);
    }
}
pub(crate) fn run(env:&mut Environment) {
    let regs=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    INITIALIZED.store(0,SeqCst);CONCURRENT.store(0,SeqCst);ORDER.lock().unwrap().clear();
    let lock:id=msg_class![env;NSObject new];LOCK.store(lock.to_bits(),SeqCst);
    let label=env.mem.alloc_and_write_cstr(b"org.oldnewios.native.serial");
    let create=env.dyld.create_proc_address(&mut env.mem,&mut env.cpu,"_dispatch_queue_create").unwrap();
    let target:MutVoidPtr=create.call_from_host(env,(label.cast_const(),0i32));EXPECTED_QUEUE.store(target.to_bits(),SeqCst);
    let submit=env.dyld.create_proc_address(&mut env.mem,&mut env.cpu,"_dispatch_async_f").unwrap();
    let host:HostFunction=&(serial as fn(&mut Environment,MutVoidPtr));
    let serial=env.dyld.create_guest_function(&mut env.mem,"__CI_AsyncInitialization",host);
    assert_eq!(call(env,"_objc_sync_enter",lock.cast()),0);
    for index in [1u32,2] {let _:()=submit.call_from_host(env,(target,MutVoidPtr::from_bits(index),serial));}
    assert!(ORDER.lock().unwrap().is_empty(),"dispatch_async executed inline");
    // Let a real worker attempt the initialization lock, then publish the
    // completed singleton state before releasing it, exactly like @synchronized.
    env.sleep(Duration::from_millis(5));
    assert!(ORDER.lock().unwrap().is_empty());
    INITIALIZED.store(1,SeqCst);assert_eq!(call(env,"_objc_sync_exit",lock.cast()),0);
    let deadline=Instant::now()+Duration::from_secs(10);
    while ORDER.lock().unwrap().len()!=2 {assert!(Instant::now()<deadline);env.sleep(Duration::from_millis(1));}
    assert_eq!(*ORDER.lock().unwrap(),vec![1,2]);
    let host:HostFunction=&(concurrent as fn(&mut Environment,MutVoidPtr));
    let concurrent=env.dyld.create_guest_function(&mut env.mem,"__CI_ConcurrentProgress",host);
    for index in [1u32,2] {let _:()=submit.call_from_host(env,(MutVoidPtr::from_bits(3),MutVoidPtr::from_bits(index),concurrent));}
    let deadline=Instant::now()+Duration::from_secs(10);
    while CONCURRENT.load(SeqCst)!=3 {assert!(Instant::now()<deadline);env.sleep(Duration::from_millis(1));}
    release(env,lock);env.mem.free(label.cast());
    *env.cpu.regs_mut()=regs;env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-DISPATCH-WORKERS-TEST] native iOS27 deferred background callbacks, constructor lock handoff, actual worker identity, serial FIFO and independent concurrent progress passed");
}
