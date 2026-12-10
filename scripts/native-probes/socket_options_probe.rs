/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Query socket state through the real ARM32 five-argument C ABI on iOS27.
use crate::{
    abi::CallFromHost,
    mem::{MutPtr, MutVoidPtr},
    Environment,
};
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let network = env.options.network_access;
    env.options.network_access = true;
    let create = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_socket")
        .unwrap();
    let query = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_getsockopt")
        .unwrap();
    let output = env.mem.alloc(12);
    let length = env.mem.alloc_and_write(4u32);
    for kind in [1i32, 2] {
        let descriptor: i32 = create.call_from_host(env, (2i32, kind, 0i32));
        assert!(descriptor >= 3);
        for capacity in [0u32, 1, 3, 4, 8] {
            env.mem.bytes_at_mut(output.cast(), 12).fill(0xa5);
            env.mem.write(length, capacity);
            let payload: MutVoidPtr = (output.cast::<u8>() + 2).cast();
            let result: i32 =
                query.call_from_host(env, (descriptor, 0xffffi32, 0x1008i32, payload, length));
            assert_eq!(result, 0);
            let copied = capacity.min(4);
            assert_eq!(env.mem.read(length), copied);
            let bytes = env.mem.bytes_at(output.cast(), 12);
            assert_eq!(&bytes[..2], &[0xa5; 2]);
            assert_eq!(
                &bytes[2..2 + copied as usize],
                &kind.to_le_bytes()[..copied as usize]
            );
            assert!(bytes[2 + copied as usize..].iter().all(|&b| b == 0xa5));
        }
        env.mem.write(length, 4u32);
        let result: i32 =
            query.call_from_host(env, (descriptor, 0xffffi32, 0x1007i32, output, length));
        assert_eq!(result, 0);
        assert_eq!(env.mem.read(output.cast::<i32>()), 0);
        let result: i32 =
            query.call_from_host(env, (descriptor, 0xffffi32, 0x7fffi32, output, length));
        assert_eq!(result, -1);
        let result: i32 = query.call_from_host(
            env,
            (
                descriptor,
                0xffffi32,
                0x1008i32,
                output,
                MutPtr::<u32>::null(),
            ),
        );
        assert_eq!(result, -1);
        assert_eq!(crate::libc::posix_io::close(env, descriptor), 0);
        let result: i32 =
            query.call_from_host(env, (descriptor, 0xffffi32, 0x1008i32, output, length));
        assert_eq!(result, -1);
    }
    env.mem.free(output);
    env.mem.free(length.cast());
    env.options.network_access = network;
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-SOCKET-OPTIONS-TEST] native iOS27 ARM32 TCP/UDP SO_TYPE, SO_ERROR, zero/short/oversized result buffers and guards, unsupported options, null lengths and closed descriptors passed");
}
