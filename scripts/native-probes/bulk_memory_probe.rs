//! Native iOS27 guest libc range/alias contracts and isolated bulk timings.
use crate::{
    abi::CallFromHost,
    mem::{ConstVoidPtr, MutVoidPtr, Ptr},
    Environment,
};
pub(crate) fn run(env: &mut Environment) {
    let saved = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let clear = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_memset")
        .unwrap();
    let checked = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "___memset_chk")
        .unwrap();
    let compare = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_memcmp")
        .unwrap();
    let find = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_memchr")
        .unwrap();
    let bytes = 2 * 1024 * 1024u32;
    let allocation = env.mem.alloc(bytes + 64);
    let dest: MutVoidPtr = (allocation.cast::<u8>() + 16).cast();
    for length in [
        0, 1, 15, 16, 17, 31, 32, 63, 64, 255, 256, 4095, 4096, 65537, bytes,
    ] {
        for value in [0i32, 0x17f, -1] {
            env.mem
                .bytes_at_mut(allocation.cast(), bytes + 64)
                .fill(0xa5);
            let returned: MutVoidPtr = clear.call_from_host(env, (dest, value, length));
            assert_eq!(returned, dest);
            assert!(env
                .mem
                .bytes_at(dest.cast(), length)
                .iter()
                .all(|&byte| byte == value as u8));
            assert_eq!(env.mem.bytes_at(allocation.cast(), 16), &[0xa5; 16]);
            assert!(env
                .mem
                .bytes_at((dest.cast::<u8>() + length).cast(), 16)
                .iter()
                .all(|&byte| byte == 0xa5));
        }
    }
    env.mem.bytes_at_mut(allocation.cast(), 128).fill(0xa5);
    let returned: MutVoidPtr = checked.call_from_host(env, (dest, 0x42i32, 25u32, 17u32));
    assert_eq!(returned, dest);
    assert_eq!(env.mem.bytes_at(dest.cast(), 17), &[0x42; 17]);
    assert_eq!(env.mem.read(dest.cast::<u8>() + 17), 0xa5u8);
    let zero: MutVoidPtr = clear.call_from_host(env, (MutVoidPtr::null(), 0i32, 0u32));
    assert!(zero.is_null());
    for width in [4, 8, 16] {
        let name = format!("_memset_pattern{width}");
        let function = env
            .dyld
            .create_proc_address(&mut env.mem, &mut env.cpu, &name)
            .unwrap();
        for length in [1u32, 3, 17, 31, 63] {
            env.mem.bytes_at_mut(allocation.cast(), 128).fill(0xa5);
            let pattern = dest.cast::<u8>() + 2;
            let sample: Vec<u8> = (0..width).map(|i| (i * 13 + 3) as u8).collect();
            env.mem
                .bytes_at_mut(pattern, width)
                .copy_from_slice(&sample);
            let before = env.mem.read(dest.cast::<u8>() + length);
            let _: () = function.call_from_host(
                env,
                (
                    dest,
                    pattern.cast_const().cast::<std::ffi::c_void>(),
                    length,
                ),
            );
            let actual = env.mem.bytes_at(dest.cast(), length);
            for (i, &byte) in actual.iter().enumerate() {
                assert_eq!(byte, sample[i % sample.len()]);
            }
            assert_eq!(env.mem.read(dest.cast::<u8>() + length), before);
        }
    }
    let other = allocation.cast::<u8>() + 512;
    for i in 0..256 {
        env.mem.write(dest.cast::<u8>() + i, i as u8);
        env.mem.write(other + i, i as u8);
    }
    let equal: i32 = compare.call_from_host(
        env,
        (
            dest.cast_const(),
            other.cast_const().cast::<std::ffi::c_void>(),
            256u32,
        ),
    );
    assert_eq!(equal, 0);
    env.mem.write(other + 128, 0xffu8);
    let less: i32 = compare.call_from_host(
        env,
        (
            dest.cast_const(),
            other.cast_const().cast::<std::ffi::c_void>(),
            256u32,
        ),
    );
    assert!(less < 0);
    let greater: i32 = compare.call_from_host(
        env,
        (
            other.cast_const().cast::<std::ffi::c_void>(),
            dest.cast_const(),
            256u32,
        ),
    );
    assert!(greater > 0);
    let found: ConstVoidPtr = find.call_from_host(env, (dest.cast_const(), 0x150i32, 256u32));
    assert_eq!(found.to_bits(), dest.to_bits() + 80);
    let missing: ConstVoidPtr = find.call_from_host(env, (dest.cast_const(), 0xffi32, 128u32));
    assert!(missing.is_null());
    let empty: i32 =
        compare.call_from_host(env, (ConstVoidPtr::null(), ConstVoidPtr::null(), 0u32));
    assert_eq!(empty, 0);
    let empty: ConstVoidPtr = find.call_from_host(env, (ConstVoidPtr::null(), 1i32, 0u32));
    assert!(empty.is_null());
    let start = std::time::Instant::now();
    let _: MutVoidPtr = clear.call_from_host(env, (dest, 0i32, bytes));
    let bulk = start.elapsed();
    let start = std::time::Instant::now();
    for i in 0..bytes {
        env.mem.write(dest.cast::<u8>() + i, 1u8);
    }
    let reference = start.elapsed();
    eprintln!("[CI-BULK-MEMORY-TIMING] bytes={bytes} native_fill_us={} checked_byte_loop_us={}; isolated API sample, not game FPS",bulk.as_micros(),reference.as_micros());
    env.mem.free(allocation);
    *env.cpu.regs_mut() = saved;
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-BULK-MEMORY-TEST] native iOS27 guest exports: byte truncation, zero/null lengths, bounded checked writes, guard preservation, all pattern widths and aliased patterns, comparison signs and bounded search passed");
}
