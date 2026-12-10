//! Exercise page ownership through the real ARM32 guest mmap/munmap ABI.
use crate::{abi::{CallFromHost, GuestFunction}, mem::MutVoidPtr, Environment};
const PAGE: u32 = 4096;
fn map(env: &mut Environment, function: GuestFunction, address: MutVoidPtr, size: u32, flags: i32) -> MutVoidPtr {
    function.call_from_host(env, (address, size, 0i32, flags, -1i32, 0i64))
}
fn unmap(env: &mut Environment, function: GuestFunction, address: MutVoidPtr, size: u32) {
    let result: i32 = function.call_from_host(env, (address, size)); assert_eq!(result, 0);
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs(); let cpsr = env.cpu.cpsr();
    let mmap = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, "_mmap").unwrap();
    let munmap = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, "_munmap").unwrap();
    let baseline = env.mem.allocation_statistics();
    let base = map(env, mmap, MutVoidPtr::null(), 3 * PAGE + 1, 0x1002);
    assert_ne!(base.to_bits(), u32::MAX); assert_eq!(base.to_bits() % PAGE, 0);
    let allocated = env.mem.allocation_statistics();
    assert_eq!(allocated[0], baseline[0] + 1); assert_eq!(allocated[1], baseline[1] + 4 * PAGE);
    env.mem.bytes_at_mut(base.cast(), 4 * PAGE).fill(0xa5);
    let middle = MutVoidPtr::from_bits(base.to_bits() + PAGE);
    let fixed = map(env, mmap, middle, 2 * PAGE, 0x1012);
    assert_eq!(fixed, middle);
    assert!(env.mem.bytes_at(middle.cast(), 2 * PAGE).iter().all(|byte| *byte == 0));
    assert!(env.mem.bytes_at(base.cast(), PAGE).iter().all(|byte| *byte == 0xa5));
    let tail = MutVoidPtr::from_bits(base.to_bits() + 3 * PAGE);
    assert!(env.mem.bytes_at(tail.cast(), PAGE).iter().all(|byte| *byte == 0xa5));
    unmap(env, munmap, middle, 2 * PAGE);
    let split = env.mem.allocation_statistics();
    assert_eq!(split[0], baseline[0] + 2); assert_eq!(split[1], baseline[1] + 2 * PAGE);
    // Fixed replacement spanning an existing extent and an unmapped hole.
    let fixed = map(env, mmap, base, 3 * PAGE, 0x1012); assert_eq!(fixed, base);
    assert!(env.mem.bytes_at(base.cast(), 3 * PAGE).iter().all(|byte| *byte == 0));
    assert!(env.mem.bytes_at(tail.cast(), PAGE).iter().all(|byte| *byte == 0xa5));
    unmap(env, munmap, base, 4 * PAGE);
    assert_eq!(&env.mem.allocation_statistics()[..2], &baseline[..2]);
    // Both-side coalescing must make all four pages available at the same address.
    assert_eq!(map(env, mmap, base, 4 * PAGE, 0x1012), base);
    unmap(env, munmap, base, PAGE);
    unmap(env, munmap, tail, PAGE);
    let trim = env.mem.allocation_statistics();
    assert_eq!(trim[0], baseline[0] + 1); assert_eq!(trim[1], baseline[1] + 2 * PAGE);
    unmap(env, munmap, middle, 2 * PAGE);
    assert_eq!(&env.mem.allocation_statistics()[..2], &baseline[..2]);
    for (address, size, flags) in [(MutVoidPtr::null(), 0, 0x1002), (base, u32::MAX, 0x1012),
        (MutVoidPtr::from_bits(base.to_bits() + 1), PAGE, 0x1012),
        (MutVoidPtr::from_bits(0xfffff000), 2 * PAGE, 0x1012)] {
        assert_eq!(map(env, mmap, address, size, flags).to_bits(), u32::MAX);
    }
    let ordinary = env.mem.alloc(2 * PAGE);
    env.mem.bytes_at_mut(ordinary.cast(), 2 * PAGE).fill(0x71);
    assert_eq!(map(env, mmap, ordinary, PAGE, 0x1012).to_bits(), u32::MAX);
    assert!(env.mem.bytes_at(ordinary.cast(), 2 * PAGE).iter().all(|byte| *byte == 0x71));
    env.mem.free(ordinary);
    // Valid empty/unmapped ranges succeed without affecting other allocations.
    unmap(env, munmap, base, 4 * PAGE);
    assert_eq!(&env.mem.allocation_statistics()[..2], &baseline[..2]);
    *env.cpu.regs_mut() = regs; env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-MMAP-RANGES-TEST] native iOS27 ARM32 fixed anonymous reset, adjacent guards, partial holes/trims, fixed refill, both-side reuse, allocation statistics and invalid/collision rejection passed; page protections are not enforced");
}
