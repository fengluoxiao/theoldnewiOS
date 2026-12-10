//! Exercise real compiler-runtime ABI and production dyld routes on iOS27.
use crate::{
    abi::{CallFromHost, GuestFunction},
    mach_o::{DyldIndirectSymbolInfo, MachO, Section, SectionType},
    mem::{MutPtr, MutVoidPtr},
    Environment,
};
use std::collections::HashMap;
fn host(env: &mut Environment, name: &str) -> GuestFunction {
    env.dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, name)
        .unwrap()
}
fn legacy(env: &Environment, name: &str) -> GuestFunction {
    let image = env
        .bins
        .iter()
        .find(|image| image.name == "libgcc_s.1.dylib")
        .expect("real bundled libgcc required for independent reference");
    GuestFunction::from_addr_with_thumb_bit(image.exported_symbols[name])
}
pub(crate) fn run(env: &mut Environment) {
    let saved = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let signed = [
        i64::MIN,
        i64::MIN + 1,
        -0x123456789abc,
        -65537,
        -1,
        0,
        1,
        7,
        65537,
        0x123456789abc,
        i64::MAX,
    ];
    let unsigned = [
        0,
        1,
        7,
        65537,
        0xffffffff,
        0x100000001,
        0x8000000000000000,
        u64::MAX,
    ];
    let mut checks = 0;
    for (quotient, remainder) in [("___divdi3", "___moddi3"), ("___divsi3", "___modsi3")] {
        let hq = host(env, quotient);
        let hr = host(env, remainder);
        let gq = legacy(env, quotient);
        let gr = legacy(env, remainder);
        for a in signed {
            for b in signed {
                if b == 0 {
                    continue;
                }
                if quotient.ends_with("di3") {
                    let q: i64 = hq.call_from_host(env, (a, b));
                    let r: i64 = hr.call_from_host(env, (a, b));
                    assert_eq!(q, (i128::from(a) / i128::from(b)) as i64);
                    assert_eq!(r, (i128::from(a) % i128::from(b)) as i64);
                    let oldq: i64 = gq.call_from_host(env, (a, b));
                    let oldr: i64 = gr.call_from_host(env, (a, b));
                    assert_eq!((q, r), (oldq, oldr));
                } else {
                    let (a, b) = (a as i32, b as i32);
                    if b == 0 {
                        continue;
                    }
                    let q: i32 = hq.call_from_host(env, (a, b));
                    let r: i32 = hr.call_from_host(env, (a, b));
                    assert_eq!(q, (i64::from(a) / i64::from(b)) as i32);
                    assert_eq!(r, (i64::from(a) % i64::from(b)) as i32);
                    let oldq: i32 = gq.call_from_host(env, (a, b));
                    let oldr: i32 = gr.call_from_host(env, (a, b));
                    assert_eq!((q, r), (oldq, oldr));
                }
                checks += 1;
            }
        }
    }
    for (quotient, remainder) in [("___udivdi3", "___umoddi3"), ("___udivsi3", "___umodsi3")] {
        let hq = host(env, quotient);
        let hr = host(env, remainder);
        let gq = legacy(env, quotient);
        let gr = legacy(env, remainder);
        for a in unsigned {
            for b in unsigned {
                if b == 0 {
                    continue;
                }
                if quotient.ends_with("di3") {
                    let q: u64 = hq.call_from_host(env, (a, b));
                    let r: u64 = hr.call_from_host(env, (a, b));
                    assert_eq!((q, r), (a / b, a % b));
                    let oldq: u64 = gq.call_from_host(env, (a, b));
                    let oldr: u64 = gr.call_from_host(env, (a, b));
                    assert_eq!((q, r), (oldq, oldr));
                } else {
                    let (a, b) = (a as u32, b as u32);
                    if b == 0 {
                        continue;
                    }
                    let q: u32 = hq.call_from_host(env, (a, b));
                    let r: u32 = hr.call_from_host(env, (a, b));
                    assert_eq!((q, r), (a / b, a % b));
                    let oldq: u32 = gq.call_from_host(env, (a, b));
                    let oldr: u32 = gr.call_from_host(env, (a, b));
                    assert_eq!((q, r), (oldq, oldr));
                }
                checks += 1;
            }
        }
    }
    verify_combined(env);
    verify_binding(env);
    timing(env);
    *env.cpu.regs_mut() = saved;
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-NATIVE-INTEGER-TEST] iOS27 {checks} signed/unsigned32/64 quotient+remainder pairs agree with original ARM32 libgcc and independent wide arithmetic; combined stack argument, overflow/zero guards and actual lazy/nonlazy/relocation/dlsym routes passed");
}
fn verify_combined(env: &mut Environment) {
    let memory = env.mem.alloc(32);
    let pointer = (memory.cast::<u8>() + 8).cast::<i64>();
    for a in [i64::MIN, -0x123456789abc, 0, i64::MAX] {
        for b in [-17i64, -1, 0, 1, 65537] {
            env.mem.bytes_at_mut(memory.cast(), 32).fill(0xa5);
            let function = host(env, "___divmoddi4");
            let q: i64 = function.call_from_host(env, (a, b, pointer));
            let expected = if b == 0 {
                (0, 0)
            } else {
                (
                    (i128::from(a) / i128::from(b)) as i64,
                    (i128::from(a) % i128::from(b)) as i64,
                )
            };
            assert_eq!((q, env.mem.read(pointer)), expected);
            assert_eq!(env.mem.bytes_at(memory.cast(), 8), &[0xa5; 8]);
            assert_eq!(
                env.mem.bytes_at((memory.cast::<u8>() + 16).cast(), 16),
                &[0xa5; 16]
            );
            let null: i64 = function.call_from_host(env, (a, b, MutPtr::<i64>::null()));
            assert_eq!(null, q);
            let function = host(env, "___divmodsi4");
            let (a, b) = (a as i32, b as i32);
            let q: i32 = function.call_from_host(env, (a, b, pointer.cast::<i32>()));
            let expected = if b == 0 {
                (0, 0)
            } else {
                (
                    (i64::from(a) / i64::from(b)) as i32,
                    (i64::from(a) % i64::from(b)) as i32,
                )
            };
            assert_eq!((q, env.mem.read(pointer.cast::<i32>())), expected);
        }
    }
    for a in [0, 1, 0xffffffffffffffffu64] {
        for b in [0, 1, 17, 0x100000001u64] {
            let function = host(env, "___udivmoddi4");
            let q: u64 = function.call_from_host(env, (a, b, pointer.cast::<u64>()));
            assert_eq!(
                (q, env.mem.read(pointer.cast::<u64>())),
                if b == 0 { (0, 0) } else { (a / b, a % b) }
            );
            let function = host(env, "___udivmodsi4");
            let (a, b) = (a as u32, b as u32);
            let q: u32 = function.call_from_host(env, (a, b, pointer.cast::<u32>()));
            assert_eq!(
                (q, env.mem.read(pointer.cast::<u32>())),
                if b == 0 { (0, 0) } else { (a / b, a % b) }
            );
        }
    }
    env.mem.free(memory);
}
fn verify_binding(env: &mut Environment) {
    let base = env.mem.alloc(4096);
    let address = base.to_bits();
    let write_stub = |env: &mut Environment| {
        for (offset, word) in [
            (0, 0xe59fc000),
            (4, 0xe59cf000),
            (8, address + 0x30),
            (0x30, 0),
            (0x40, 0),
            (0x44, 0),
            (0x4c, 0),
            (0x80, 0xe3a0004d),
            (0x84, 0xe12fff1e),
        ] {
            env.mem
                .write(MutPtr::<u32>::from_bits(address + offset), word);
        }
    };
    write_stub(env);
    let mut sections = Vec::new();
    for (name, offset, size, type_, entry, symbols) in [
        (
            "__symbol_stub4",
            0,
            12,
            SectionType::SymbolStubs,
            12,
            vec![Some("___divsi3".to_owned())],
        ),
        (
            "__nl_symbol_ptr",
            0x40,
            8,
            SectionType::NonLazySymbolPointers,
            4,
            vec![
                Some("___udivdi3".to_owned()),
                Some("__Unwind_SjLj_Register".to_owned()),
            ],
        ),
    ] {
        sections.push(Section {
            name: name.into(),
            addr: address + offset,
            size,
            type_,
            dyld_indirect_symbol_info: Some(DyldIndirectSymbolInfo {
                entry_size: entry,
                indirect_undef_symbols: symbols,
            }),
        });
    }
    let image = MachO {
        name: "NativeIntegerImportFixture".into(),
        dynamic_libraries: vec!["/usr/lib/libgcc_s.1.dylib".into()],
        sections,
        exported_symbols: HashMap::new(),
        dynamic_exports: HashMap::new(),
        external_relocations: vec![(address + 0x4c, "___modsi3".into())],
        entry_point_pc: None,
        entry_point_is_lc_main: false,
        last_segment_end: address + 4096,
        text_base: address,
    };
    let index = env.bins.len();
    env.bins.push(image);
    crate::dyld::ci_prepare_integer_import(env, index);
    let divide = GuestFunction::from_addr_with_thumb_bit(address);
    let q: i32 = divide.call_from_host(env, (-100i32, 7i32));
    assert_eq!(q, -14);
    assert_eq!(
        env.mem.read(MutPtr::<u32>::from_bits(address + 0x30)),
        host(env, "___divsi3").addr_with_thumb_bit()
    );
    assert_eq!(
        env.mem.read(MutPtr::<u32>::from_bits(address + 0x40)),
        host(env, "___udivdi3").addr_with_thumb_bit()
    );
    assert_eq!(
        env.mem.read(MutPtr::<u32>::from_bits(address + 0x4c)),
        host(env, "___modsi3").addr_with_thumb_bit()
    );
    assert_eq!(
        env.mem.read(MutPtr::<u32>::from_bits(address + 0x44)),
        legacy(env, "__Unwind_SjLj_Register").addr_with_thumb_bit()
    );
    let lookup = host(env, "_dlsym");
    let symbol = env.mem.alloc_and_write_cstr(b"__divsi3");
    let found: MutVoidPtr = lookup.call_from_host(
        env,
        (MutVoidPtr::from_bits((-2i32) as u32), symbol.cast_const()),
    );
    assert_eq!(
        found.to_bits(),
        host(env, "___divsi3").addr_with_thumb_bit()
    );
    let own = address + 0x80;
    let previous = env.bins[0].exported_symbols.insert("___divsi3".into(), own);
    let dynamic = env.bins[0].dynamic_exports.insert("___divsi3".into(), own);
    write_stub(env);
    crate::dyld::ci_prepare_integer_import(env, index);
    let q: i32 = divide.call_from_host(env, (-100i32, 7i32));
    assert_eq!(q, 77, "cached host symbol concealed application export");
    let found: MutVoidPtr = lookup.call_from_host(
        env,
        (MutVoidPtr::from_bits((-2i32) as u32), symbol.cast_const()),
    );
    assert_eq!(found.to_bits(), own);
    if let Some(value) = previous {
        env.bins[0]
            .exported_symbols
            .insert("___divsi3".into(), value);
    } else {
        env.bins[0].exported_symbols.remove("___divsi3");
    }
    if let Some(value) = dynamic {
        env.bins[0]
            .dynamic_exports
            .insert("___divsi3".into(), value);
    } else {
        env.bins[0].dynamic_exports.remove("___divsi3");
    }
    env.mem.free(symbol.cast());
    env.bins.pop();
    env.mem.free(base);
}
fn timing(env: &mut Environment) {
    let old = legacy(env, "___udivsi3");
    let native = host(env, "___udivsi3");
    let mut checksums = Vec::new();
    let mut timings = Vec::new();
    for function in [old, native] {
        let start = std::time::Instant::now();
        let mut sum = 0u64;
        for i in 0..2048u32 {
            let result: u32 =
                function.call_from_host(env, (0xf1234567u32.wrapping_sub(i * 65537), 7u32));
            sum = sum.wrapping_add(u64::from(result));
        }
        timings.push(start.elapsed().as_micros());
        checksums.push(sum);
    }
    assert_eq!(checksums[0], checksums[1]);
    eprintln!("[CI-NATIVE-INTEGER-TIMING] calls=2048 legacy_arm_us={} native_host_us={} isolated runtime-helper benchmark, not game FPS",timings[0],timings[1]);
}
