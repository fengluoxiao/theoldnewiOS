//! Exercise actual exported pthread APIs and inline ARM32 TSD access on iOS27.
use crate::{Environment, abi::{GuestFunction,CallFromHost}, cpu::Cpu, mem::{MutPtr, Ptr}};
fn call(env: &mut Environment, name: &str, words: &[u32]) -> u32 {
    let proc = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, name).unwrap();
    for (i, value) in words.iter().enumerate() { env.cpu.regs_mut()[i] = *value; }
    proc.call_without_pushing_stack_frame(env);
    env.cpu.regs()[0]
}
pub fn run(env: &mut Environment) {
    let regs = *env.cpu.regs(); let cpsr = env.cpu.cpsr();
    verify_attributes(env);
    let out: MutPtr<u32> = env.mem.alloc(4).cast();
    assert_eq!(call(env, "_pthread_key_create", &[out.to_bits(), 0]), 0);
    let key: u32 = env.mem.read(out); assert!((256..768).contains(&key));
    assert_eq!(call(env, "_pthread_getspecific", &[key]), 0);
    assert_eq!(call(env, "_pthread_setspecific", &[key, 0x12345678]), 0);
    let code = env.mem.alloc(8);
    env.mem.write(code.cast::<u32>(), 0xee1d0f70u32); // MRC p15,0,r0,c13,c0,3
    env.mem.write((code + 4u32).cast::<u32>(), 0xe12fff1eu32);
    let base: u32 = GuestFunction::from_addr_with_thumb_bit(code.to_bits()).call_from_host(env, ());
    assert_eq!(base, crate::libc::pthread::key::thread_pointer(env));
    let slot: MutPtr<u32> = Ptr::from_bits(base + key * 4);
    assert_eq!(env.mem.read(slot), 0x12345678u32);
    env.mem.write(slot, 0x76543210u32);
    assert_eq!(call(env, "_pthread_getspecific", &[key]), 0x76543210);
    let self_pointer = call(env, "_pthread_self", &[]);
    assert_eq!(env.mem.read(MutPtr::<u32>::from_bits(base)), self_pointer);
    assert_eq!(call(env, "_pthread_key_delete", &[key]), 0);
    assert_eq!(env.mem.read(slot), 0u32);
    assert_eq!(call(env, "_pthread_setspecific", &[key, 1]), 22);
    assert_eq!(call(env, "_pthread_key_create", &[out.to_bits(), 0]), 0);
    assert_eq!(env.mem.read(out), key);
    assert_eq!(call(env, "_pthread_getspecific", &[key]), 0);
    call(env, "_pthread_key_delete", &[key]);
    env.mem.free(out.cast()); env.mem.free(code);
    env.cpu.regs_mut().copy_from_slice(&regs); env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-TSD-TEST] native iOS27 MRC/pthread bidirectional storage, pthread_self, deletion and key reuse passed");
}

fn verify_attributes(env: &mut Environment) {
    let attr=env.mem.alloc(40);
    let independent=env.mem.alloc(40);
    let output=env.mem.alloc(16).cast::<u32>();
    assert_eq!(call(env,"_pthread_attr_init",&[attr.to_bits()]),0);
    assert_eq!(call(env,"_pthread_attr_init",&[independent.to_bits()]),0);
    for i in 0..4 { env.mem.write(output+i,0x12345678u32); }
    let parameter=(output+1).to_bits();
    assert_eq!(call(env,"_pthread_attr_getschedparam",&[attr.to_bits(),parameter]),0);
    assert_eq!(env.mem.read(output+1),0u32);
    assert_eq!(env.mem.read(output+2),0u32,"all eight Darwin sched_param output bytes initialized");
    assert_eq!(call(env,"_pthread_attr_getschedpolicy",&[attr.to_bits(),parameter]),0);
    assert_eq!(env.mem.read(output+1),1u32);
    assert_eq!(call(env,"_pthread_attr_setschedpolicy",&[attr.to_bits(),2]),0);
    env.mem.write(output+1,18u32);
    assert_eq!(call(env,"_pthread_attr_setschedparam",&[attr.to_bits(),parameter]),0);
    env.mem.write(output+1,0xffffffffu32);env.mem.write(output+2,0xffffffffu32);
    assert_eq!(call(env,"_pthread_attr_getschedparam",&[attr.to_bits(),parameter]),0);
    assert_eq!(env.mem.read(output+1),18u32);assert_eq!(env.mem.read(output+2),0u32);
    assert_eq!(call(env,"_pthread_attr_getschedpolicy",&[attr.to_bits(),parameter]),0);
    assert_eq!(env.mem.read(output+1),2u32);
    assert_eq!(call(env,"_pthread_attr_getschedparam",&[independent.to_bits(),parameter]),0);
    assert_eq!(env.mem.read(output+1),0u32,"attributes remain independent");
    assert_eq!(call(env,"_pthread_attr_getschedparam",&[0,parameter]),22);
    assert_eq!(call(env,"_pthread_attr_getschedparam",&[attr.to_bits(),0]),22);
    assert_eq!(call(env,"_pthread_attr_getschedpolicy",&[0,parameter]),22);
    assert_eq!(call(env,"_pthread_attr_getschedpolicy",&[attr.to_bits(),0]),22);
    assert_eq!(call(env,"_pthread_attr_destroy",&[attr.to_bits()]),0);
    env.mem.write(output+1,0xabcdef01u32);
    assert_eq!(call(env,"_pthread_attr_getschedparam",&[attr.to_bits(),parameter]),22);
    assert_eq!(env.mem.read(output+1),0xabcdef01u32,"invalid attribute must not write output");
    assert_eq!(env.mem.read(output),0x12345678u32);
    assert_eq!(env.mem.read(output+3),0x12345678u32,"output guard intact");
    assert_eq!(call(env,"_pthread_attr_destroy",&[independent.to_bits()]),0);
    env.mem.free(attr);env.mem.free(independent);env.mem.free(output.cast());
    eprintln!("[CI-PTHREAD-ATTR-TEST] native iOS27 scheduling attribute roundtrip, independent objects, Darwin eight-byte output, invalid/null inputs and guard boundaries passed");
}
