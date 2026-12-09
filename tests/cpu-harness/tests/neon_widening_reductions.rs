use oldnewios_cpu_tests::{
    cpu::{Cpu, CpuContext, CpuState},
    mem::Mem,
};
fn run(mut opcode: u32, thumb: bool, initial: [u32; 64]) -> [u32; 64] {
    if thumb {
        opcode = (opcode & 0x00ff_ffff)
            | if opcode & 0x0100_0000 != 0 {
                0xff00_0000
            } else {
                0xef00_0000
            };
    }
    let mut mem = Mem::new();
    mem.load(
        0x1000,
        &if thumb {
            opcode.rotate_left(16).to_le_bytes()
        } else {
            opcode.to_le_bytes()
        },
    );
    let mut cpu = Cpu::new(Some(&mut mem));
    let mut context = CpuContext::new();
    context.regs[15] = 0x1000;
    context.cpsr = 0xa8000010 | if thumb { 0x20 } else { 0 };
    context.extregs = initial;
    context.fpscr = 0x08000080;
    cpu.swap_context(&mut context);
    assert!(
        matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal),
        "{opcode:08x}"
    );
    cpu.swap_context(&mut context);
    assert_eq!(context.fpscr, 0x08000080);
    assert_eq!(context.cpsr & !0x20, 0xa8000010);
    assert_eq!(context.regs[15], 0x1004);
    context.extregs
}
fn register(initial: &[u32; 64], d: usize, q: bool) -> Vec<u8> {
    initial[d * 2..d * 2 + if q { 4 } else { 2 }]
        .iter()
        .flat_map(|x| x.to_le_bytes())
        .collect()
}
fn values(bytes: &[u8], width: u32, unsigned: bool) -> Vec<i128> {
    bytes
        .chunks_exact((width / 8) as usize)
        .map(|chunk| {
            let value = chunk
                .iter()
                .enumerate()
                .fold(0u64, |a, (i, b)| a | u64::from(*b) << (8 * i));
            if unsigned {
                i128::from(value)
            } else {
                i128::from((value << (64 - width)) as i64 >> (64 - width))
            }
        })
        .collect()
}
fn result(initial: [u32; 64], d: usize, bytes: &[u8]) -> [u32; 64] {
    let mut expected = initial;
    for (index, chunk) in bytes.chunks_exact(4).enumerate() {
        expected[d * 2 + index] = u32::from_le_bytes(chunk.try_into().unwrap());
    }
    expected
}
fn encode(base: u32, d: usize, n: usize, m: usize) -> u32 {
    base | ((d as u32 & 15) << 12)
        | ((d as u32 & 16) << 18)
        | ((n as u32 & 15) << 16)
        | ((n as u32 & 16) << 3)
        | (m as u32 & 15)
        | ((m as u32 & 16) << 1)
}
#[cfg(target_arch = "aarch64")]
unsafe fn native_pair(
    a: [u8; 16],
    old: [u8; 16],
    width: u32,
    unsigned: bool,
    accumulate: bool,
    q: bool,
) -> Vec<u8> {
    use std::{arch::aarch64::*, mem::transmute};
    macro_rules! pair {
        ($n:ident,$ac:ident,$nq:ident,$acq:ident) => {{
            if q {
                let output: [u8; 16] = transmute(if accumulate {
                    $acq(transmute(old), transmute(a))
                } else {
                    $nq(transmute(a))
                });
                output.to_vec()
            } else {
                let a: [u8; 8] = a[..8].try_into().unwrap();
                let old: [u8; 8] = old[..8].try_into().unwrap();
                let output: [u8; 8] = transmute(if accumulate {
                    $ac(transmute(old), transmute(a))
                } else {
                    $n(transmute(a))
                });
                output.to_vec()
            }
        }};
    }
    match (width, unsigned) {
        (8, false) => pair!(vpaddl_s8, vpadal_s8, vpaddlq_s8, vpadalq_s8),
        (8, true) => pair!(vpaddl_u8, vpadal_u8, vpaddlq_u8, vpadalq_u8),
        (16, false) => pair!(vpaddl_s16, vpadal_s16, vpaddlq_s16, vpadalq_s16),
        (16, true) => pair!(vpaddl_u16, vpadal_u16, vpaddlq_u16, vpadalq_u16),
        (32, false) => pair!(vpaddl_s32, vpadal_s32, vpaddlq_s32, vpadalq_s32),
        (32, true) => pair!(vpaddl_u32, vpadal_u32, vpaddlq_u32, vpadalq_u32),
        _ => unreachable!(),
    }
}
#[cfg(target_arch = "aarch64")]
unsafe fn native_abs(
    a: [u8; 8],
    b: [u8; 8],
    old: [u8; 16],
    width: u32,
    unsigned: bool,
    accumulate: bool,
) -> Vec<u8> {
    use std::{arch::aarch64::*, mem::transmute};
    macro_rules! abs {
        ($n:ident,$ac:ident) => {{
            let out: [u8; 16] = transmute(if accumulate {
                $ac(transmute(old), transmute(a), transmute(b))
            } else {
                $n(transmute(a), transmute(b))
            });
            out.to_vec()
        }};
    }
    match (width, unsigned) {
        (8, false) => abs!(vabdl_s8, vabal_s8),
        (8, true) => abs!(vabdl_u8, vabal_u8),
        (16, false) => abs!(vabdl_s16, vabal_s16),
        (16, true) => abs!(vabdl_u16, vabal_u16),
        (32, false) => abs!(vabdl_s32, vabal_s32),
        (32, true) => abs!(vabdl_u32, vabal_u32),
        _ => unreachable!(),
    }
}
fn initial(seed: u32) -> [u32; 64] {
    let mut words = [0; 64];
    let mut value = seed;
    for word in &mut words {
        value = value.wrapping_mul(1664525).wrapping_add(1013904223);
        *word = value;
    }
    words
}
#[test]
fn signed_unsigned_pairwise_widening_and_accumulation_preserve_aliases_and_flags() {
    for thumb in [false, true] {
        for q in [false, true] {
            for size in 0..3 {
                for unsigned in [false, true] {
                    for accumulate in [false, true] {
                        for (d, m) in [(0, 0), (0, if q { 2 } else { 1 }), (30, 30), (16, 0)] {
                            for seed in [0, u32::MAX, 0x80008000, 0x7fff7fff] {
                                let initial = initial(seed);
                                let width = 8 << size;
                                let source = register(&initial, m, q);
                                let old = register(&initial, d, q);
                                let pairs = values(&source, width, unsigned);
                                let old_values = values(&old, width * 2, true);
                                let mut expected = Vec::new();
                                for (i, pair) in pairs.chunks_exact(2).enumerate() {
                                    let value = (pair[0]
                                        + pair[1]
                                        + if accumulate { old_values[i] } else { 0 })
                                        as u64;
                                    expected.extend_from_slice(
                                        &value.to_le_bytes()[..(width / 4) as usize],
                                    );
                                }
                                #[cfg(target_arch = "aarch64")]
                                {
                                    let mut src = [0; 16];
                                    src[..source.len()].copy_from_slice(&source);
                                    let mut prior = [0; 16];
                                    prior[..old.len()].copy_from_slice(&old);
                                    assert_eq!(
                                        unsafe {
                                            native_pair(src, prior, width, unsigned, accumulate, q)
                                        },
                                        expected
                                    );
                                }
                                let op = encode(
                                    0xf3b00200
                                        | (size << 18)
                                        | if q { 0x40 } else { 0 }
                                        | if unsigned { 0x80 } else { 0 }
                                        | if accumulate { 0x400 } else { 0 },
                                    d,
                                    0,
                                    m,
                                );
                                assert_eq!(run(op, thumb, initial), result(initial, d, &expected));
                            }
                        }
                    }
                }
            }
        }
    }
}
#[test]
fn signed_unsigned_widening_absolute_difference_and_accumulation_cover_overlap() {
    for thumb in [false, true] {
        for size in 0..3 {
            for unsigned in [false, true] {
                for accumulate in [false, true] {
                    for (d, n, m) in [(0, 0, 1), (0, 1, 0), (30, 31, 30), (16, 17, 17)] {
                        for seed in [0, u32::MAX, 0x80008000, 0x7fff7fff] {
                            let initial = initial(seed);
                            let width = 8 << size;
                            let a = register(&initial, n, false);
                            let b = register(&initial, m, false);
                            let old = register(&initial, d, true);
                            let old_values = values(&old, width * 2, true);
                            let mut expected = Vec::new();
                            for (i, (a, b)) in values(&a, width, unsigned)
                                .into_iter()
                                .zip(values(&b, width, unsigned))
                                .enumerate()
                            {
                                let value = ((a - b).abs()
                                    + if accumulate { old_values[i] } else { 0 })
                                    as u64;
                                expected.extend_from_slice(
                                    &value.to_le_bytes()[..(width / 4) as usize],
                                );
                            }
                            #[cfg(target_arch = "aarch64")]
                            assert_eq!(
                                unsafe {
                                    native_abs(
                                        a.try_into().unwrap(),
                                        b.try_into().unwrap(),
                                        old.try_into().unwrap(),
                                        width,
                                        unsigned,
                                        accumulate,
                                    )
                                },
                                expected
                            );
                            let op = encode(
                                0xf2800000
                                    | (size << 20)
                                    | if unsigned { 0x1000000 } else { 0 }
                                    | if accumulate { 0x500 } else { 0x700 },
                                d,
                                n,
                                m,
                            );
                            assert_eq!(run(op, thumb, initial), result(initial, d, &expected));
                        }
                    }
                }
            }
        }
    }
}
