//! Native Darwin reference plus real cooperative guest-thread lock handoff.
use crate::{
    dyld::HostFunction, environment::MutexType, libc::errno::EDEADLK, mem::MutVoidPtr, Environment,
};
use std::sync::atomic::{AtomicBool, Ordering::SeqCst};
static UNLOCKED: AtomicBool = AtomicBool::new(false);
extern "C" {
    fn oldnewios_ci_native_mutex_contract() -> i32;
}
fn helper(env: &mut Environment, pointer: MutVoidPtr) -> MutVoidPtr {
    let mutex = env.mem.read(pointer.cast::<crate::MutexId>());
    env.sleep(std::time::Duration::from_millis(20));
    assert_eq!(env.unlock_mutex(mutex), Ok(0));
    UNLOCKED.store(true, SeqCst);
    env.mem.free(pointer);
    MutVoidPtr::null()
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    assert_eq!(
        unsafe { oldnewios_ci_native_mutex_contract() },
        0,
        "native iOS27 NORMAL/ERRORCHECK/RECURSIVE reference"
    );
    let mutex = env.mutex_state.init_mutex(MutexType::PTHREAD_MUTEX_NORMAL);
    assert_eq!(env.lock_mutex(mutex), Ok(1));
    UNLOCKED.store(false, SeqCst);
    let pointer = env.mem.alloc_and_write(mutex).cast();
    let function: HostFunction = &(helper as fn(&mut Environment, MutVoidPtr) -> MutVoidPtr);
    let entry = env
        .dyld
        .create_guest_function(&mut env.mem, "__CIMutexUnlock", function);
    env.new_thread(
        entry,
        pointer,
        crate::mem::Mem::SECONDARY_THREAD_DEFAULT_STACK_SIZE,
    );
    assert_eq!(env.lock_mutex(mutex), Ok(1));
    assert!(
        UNLOCKED.load(SeqCst),
        "NORMAL must wait for an actual unlock, not acquire recursively"
    );
    assert_eq!(env.unlock_mutex(mutex), Ok(0));
    assert_eq!(env.mutex_state.destroy_mutex(mutex), Ok(()));
    let checked = env
        .mutex_state
        .init_mutex(MutexType::PTHREAD_MUTEX_ERRORCHECK);
    assert_eq!(env.lock_mutex(checked), Ok(1));
    assert_eq!(env.lock_mutex(checked), Err(EDEADLK));
    assert_eq!(env.unlock_mutex(checked), Ok(0));
    assert_eq!(env.mutex_state.destroy_mutex(checked), Ok(()));
    let recursive = env
        .mutex_state
        .init_mutex(MutexType::PTHREAD_MUTEX_RECURSIVE);
    assert_eq!(env.lock_mutex(recursive), Ok(1));
    assert_eq!(env.lock_mutex(recursive), Ok(2));
    assert_eq!(env.unlock_mutex(recursive), Ok(1));
    assert_eq!(env.unlock_mutex(recursive), Ok(0));
    assert_eq!(env.mutex_state.destroy_mutex(recursive), Ok(()));
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-MUTEX-CONTRACT] actual iOS27 NORMAL self-wait/cross-thread unlock, ERRORCHECK EDEADLK/trylock and RECURSIVE reference; guest scheduler waits and wakes without recursive conversion passed");
}
