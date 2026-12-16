// CI-only API fixture. No original app, UIKit replacement or game resources.
use super::*;
use crate::objc::{id,msg,msg_class,nil,release};
use std::{sync::{Mutex,atomic::{AtomicU32,Ordering::SeqCst}},time::{Duration,Instant}};
static EVENTS:Mutex<Vec<u32>>=Mutex::new(Vec::new());
static DESTRUCTORS:AtomicU32=AtomicU32::new(0);
static FINALIZERS:AtomicU32=AtomicU32::new(0);
static EXPECTED:AtomicU32=AtomicU32::new(0);
fn function(env:&mut Environment,name:&str)->GuestFunction {
    env.dyld.create_proc_address(&mut env.mem,&mut env.cpu,name).unwrap()
}
fn event(env:&mut Environment,context:MutVoidPtr){
    let current=dispatch_get_current_queue(env);
    assert_eq!(current.to_bits(),EXPECTED.load(SeqCst));
    let value=dispatch_get_specific(env,ConstVoidPtr::from_bits(0x1450));
    assert_eq!(value.to_bits(),0x2460);
    EVENTS.lock().unwrap().push(context.to_bits());
}
fn destructor(_env:&mut Environment,context:MutVoidPtr){
    assert!(matches!(context.to_bits(),0x2460|0x2464));DESTRUCTORS.fetch_add(1,SeqCst);
}
fn finalizer(_env:&mut Environment,context:MutVoidPtr){
    assert_eq!(context.to_bits(),0x5678);FINALIZERS.fetch_add(1,SeqCst);
}
fn block_event(env:&mut Environment,block:ConstVoidPtr){
    let context=crate::libc::blocks::host::capture(env,block);
    let value:u32=msg![env;context unsignedIntValue];
    EVENTS.lock().unwrap().push(value);
}
fn wait(env:&mut Environment,predicate:impl Fn()->bool){
    let until=Instant::now()+Duration::from_secs(3);
    while !predicate(){
        assert!(Instant::now()<until,"Dispatch service fixture timed out");
        crate::frameworks::foundation::ns_operation::pump(env);
        env.sleep(Duration::from_millis(1));
    }
}
pub(crate) fn ci_dispatch_services(env:&mut Environment){
    EVENTS.lock().unwrap().clear();DESTRUCTORS.store(0,SeqCst);FINALIZERS.store(0,SeqCst);
    let pool:id=msg_class![env;NSAutoreleasePool new];
    let name=env.mem.alloc_and_write_cstr(b"same.label").cast_const().cast();
    let create=function(env,"_dispatch_queue_create");
    let target:MutVoidPtr=create.call_from_host(env,(name,0i32));
    let queue:MutVoidPtr=create.call_from_host(env,(name,0i32));
    assert_ne!(target,queue,"Identical labels must not identify the same queue");
    let target_label=dispatch_queue_get_label(env,target);
    let queue_label=dispatch_queue_get_label(env,queue);
    assert_eq!(env.mem.cstr_at_utf8(target_label.cast()).unwrap(),"same.label");
    assert_eq!(env.mem.cstr_at_utf8(queue_label.cast()).unwrap(),"same.label");
    let object:id=queue.cast();
    let retained:id=msg![env;object retain];
    assert_eq!(retained.to_bits(),queue.to_bits());release(env,retained);
    dispatch_set_target_queue(env,queue,target);
    let destroy=env.dyld.create_guest_function(&mut env.mem,"dispatch specific destructor",&(destructor as fn(&mut Environment,_)));
    let finish=env.dyld.create_guest_function(&mut env.mem,"dispatch finalizer",&(finalizer as fn(&mut Environment,_)));
    dispatch_queue_set_specific(env,target,ConstVoidPtr::from_bits(0x1450),MutVoidPtr::from_bits(0x2460),destroy);
    dispatch_set_context(env,queue,MutVoidPtr::from_bits(0x5678));dispatch_set_finalizer_f(env,queue,finish);
    assert_eq!(dispatch_get_context(env,queue).to_bits(),0x5678);
    let callback=env.dyld.create_guest_function(&mut env.mem,"dispatch queue event",&(event as fn(&mut Environment,_)));
    EXPECTED.store(queue.to_bits(),SeqCst);
    dispatch_async_f(env,queue,MutVoidPtr::from_bits(1),callback);
    dispatch_async_f(env,queue,MutVoidPtr::from_bits(2),callback);
    wait(env,||EVENTS.lock().unwrap().len()==2);
    assert_eq!(*EVENTS.lock().unwrap(),[1,2]);
    let when=dispatch_time(env,0,30_000_000);
    let started=Instant::now();
    let after=function(env,"_dispatch_after_f");
    let _:()=after.call_from_host(env,(when,queue,MutVoidPtr::from_bits(3),callback));
    assert_eq!(*EVENTS.lock().unwrap(),[1,2],"dispatch_after must not run inline");
    // Drop the caller's +1 immediately: delayed and queued work must own it.
    dispatch_release(env,queue);
    wait(env,||EVENTS.lock().unwrap().len()==3);
    assert!(started.elapsed()>=Duration::from_millis(25));
    wait(env,||FINALIZERS.load(SeqCst)==1);
    dispatch_queue_set_specific(env,target,ConstVoidPtr::from_bits(0x1450),MutVoidPtr::from_bits(0x2464),destroy);
    wait(env,||DESTRUCTORS.load(SeqCst)==1);
    dispatch_release(env,target);
    wait(env,||DESTRUCTORS.load(SeqCst)==2);
    env.mem.free(name.cast_mut());
    // The original FBS queue posts a copied block in its selected run-loop
    // modes. Running an unrelated mode must leave this callback pending.
    let mode=crate::frameworks::foundation::ns_string::get_static_str(env,"CIFrontBoardMode");
    let serial:id=msg_class![env;FBSSerialQueue queueWithMainRunLoopModes:mode];
    let invoke= &(block_event as fn(&mut Environment,ConstVoidPtr));
    let context:id=msg_class![env;NSNumber numberWithUnsignedInt:4u32];
    let block=crate::libc::blocks::host::create(env,context,invoke);
    let block_object:id=block.cast_mut().cast();
    ()=msg![env;serial performAsync:block_object];
    crate::libc::blocks::release_block(env,block);
    let run=function(env,"_CFRunLoopRunInMode");
    let other=crate::frameworks::foundation::ns_string::get_static_str(env,"CIUnrelatedMode");
    let _:i32=run.call_from_host(env,(other,0.0f64,false));
    assert_eq!(*EVENTS.lock().unwrap(),[1,2,3]);
    let _:i32=run.call_from_host(env,(mode,0.0f64,false));
    assert_eq!(*EVENTS.lock().unwrap(),[1,2,3,4]);
    assert_eq!(env.current_thread,0);
    crate::frameworks::front_board_services::ci_application_service(env);
    crate::frameworks::front_board_services::ci_scene_settings(env);
    release(env,pool);
    eprintln!("[CI-DISPATCH-SERVICES-TEST] ObjC queue identity/ownership, duplicate labels, serial targets, inherited specifics, delayed function ARM32 ABI, destructors/finalizers and FBS mode delivery passed");
}
