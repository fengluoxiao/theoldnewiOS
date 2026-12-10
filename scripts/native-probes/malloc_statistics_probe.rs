//! Native guest ABI: initialized statistics, allocation/free deltas and guards.
use crate::{abi::CallFromHost, mem::MutPtr, Environment};
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let default = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_malloc_default_zone")
        .unwrap();
    let statistics = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_malloc_zone_statistics")
        .unwrap();
    let zone: MutPtr<u32> = default.call_from_host(env, ());
    let buffer = env.mem.alloc(24).cast::<u32>();
    let output = buffer + 1;
    env.mem.bytes_at_mut(buffer.cast(), 24).fill(0xa5);
    let _: () = statistics.call_from_host(env, (zone, output));
    let baseline: [u32; 4] = std::array::from_fn(|i| env.mem.read(output + i as u32));
    assert!(baseline[0] > 0 && baseline[1] > 0);
    assert!(baseline[2] >= baseline[1] && baseline[3] >= baseline[1]);
    let allocation = env.mem.alloc(8192);
    let _: () = statistics.call_from_host(env, (zone, output));
    let allocated: [u32; 4] = std::array::from_fn(|i| env.mem.read(output + i as u32));
    assert_eq!(allocated[0], baseline[0] + 1);
    assert_eq!(allocated[1], baseline[1] + 8192);
    assert!(allocated[2] >= allocated[1]);
    env.mem.free(allocation);
    let _: () = statistics.call_from_host(env, (MutPtr::<u32>::null(), output));
    let freed: [u32; 4] = std::array::from_fn(|i| env.mem.read(output + i as u32));
    assert_eq!(freed[0], baseline[0]);
    assert_eq!(freed[1], baseline[1]);
    assert!(freed[2] >= allocated[2]);
    assert_eq!(env.mem.read(buffer), 0xa5a5a5a5u32);
    assert_eq!(env.mem.read(buffer + 5), 0xa5a5a5a5u32);
    let _: () = statistics.call_from_host(env, (zone, MutPtr::<u32>::null()));
    env.mem.free(buffer.cast());
    *env.cpu.regs_mut() = regs;
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-MALLOC-STATISTICS-TEST] passed ARM32 fields, native allocation/free deltas, peak retention and output guards; all zones share the guest pool");
}
