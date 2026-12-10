//! Shared architecture vectors; A64 hardware is an independent SIMD oracle.
#[cfg(target_arch = "aarch64")]
fn oracle_fraction<const FRACTION: u32>(
    to_integer: bool,
    unsigned: bool,
    input: [u32; 4],
) -> ([u32; 4], u32) {
    let mut output = [0u32; 4];
    let flags: u64;
    macro_rules! operation { ($instruction:literal) => { unsafe {
        let old_control: u64; let old_flags: u64;
        std::arch::asm!(
            "mrs {old_control}, fpcr", "mrs {old_flags}, fpsr",
            "msr fpcr, {standard}", "msr fpsr, xzr",
            "ldr q0, [{input}]", $instruction, "str q1, [{output}]",
            "mrs {flags}, fpsr", "msr fpcr, {old_control}", "msr fpsr, {old_flags}",
            old_control=out(reg) old_control, old_flags=out(reg) old_flags,
            flags=out(reg) flags, standard=in(reg) 0x03000000u64,
            input=in(reg) input.as_ptr(), output=in(reg) output.as_mut_ptr(),
            fraction=const FRACTION, out("v0") _, out("v1") _, options(nostack));
        let _ = (old_control, old_flags);
    }}; }
    match (to_integer, unsigned) {
        (false, false) => operation!("scvtf v1.4s, v0.4s, #{fraction}"),
        (false, true) => operation!("ucvtf v1.4s, v0.4s, #{fraction}"),
        (true, false) => operation!("fcvtzs v1.4s, v0.4s, #{fraction}"),
        (true, true) => operation!("fcvtzu v1.4s, v0.4s, #{fraction}"),
    }
    (output, flags as u32 & 0x9f)
}
#[cfg(target_arch = "aarch64")]
fn oracle(fraction: u32, to_integer: bool, unsigned: bool, input: [u32; 4]) -> ([u32; 4], u32) {
    match fraction {
        1 => oracle_fraction::<1>(to_integer, unsigned, input),
        2 => oracle_fraction::<2>(to_integer, unsigned, input),
        3 => oracle_fraction::<3>(to_integer, unsigned, input),
        4 => oracle_fraction::<4>(to_integer, unsigned, input),
        5 => oracle_fraction::<5>(to_integer, unsigned, input),
        6 => oracle_fraction::<6>(to_integer, unsigned, input),
        7 => oracle_fraction::<7>(to_integer, unsigned, input),
        8 => oracle_fraction::<8>(to_integer, unsigned, input),
        9 => oracle_fraction::<9>(to_integer, unsigned, input),
        10 => oracle_fraction::<10>(to_integer, unsigned, input),
        11 => oracle_fraction::<11>(to_integer, unsigned, input),
        12 => oracle_fraction::<12>(to_integer, unsigned, input),
        13 => oracle_fraction::<13>(to_integer, unsigned, input),
        14 => oracle_fraction::<14>(to_integer, unsigned, input),
        15 => oracle_fraction::<15>(to_integer, unsigned, input),
        16 => oracle_fraction::<16>(to_integer, unsigned, input),
        17 => oracle_fraction::<17>(to_integer, unsigned, input),
        18 => oracle_fraction::<18>(to_integer, unsigned, input),
        19 => oracle_fraction::<19>(to_integer, unsigned, input),
        20 => oracle_fraction::<20>(to_integer, unsigned, input),
        21 => oracle_fraction::<21>(to_integer, unsigned, input),
        22 => oracle_fraction::<22>(to_integer, unsigned, input),
        23 => oracle_fraction::<23>(to_integer, unsigned, input),
        24 => oracle_fraction::<24>(to_integer, unsigned, input),
        25 => oracle_fraction::<25>(to_integer, unsigned, input),
        26 => oracle_fraction::<26>(to_integer, unsigned, input),
        27 => oracle_fraction::<27>(to_integer, unsigned, input),
        28 => oracle_fraction::<28>(to_integer, unsigned, input),
        29 => oracle_fraction::<29>(to_integer, unsigned, input),
        30 => oracle_fraction::<30>(to_integer, unsigned, input),
        31 => oracle_fraction::<31>(to_integer, unsigned, input),
        32 => oracle_fraction::<32>(to_integer, unsigned, input),
        _ => unreachable!(),
    }
}
fn instruction(
    fraction: u32,
    to_integer: bool,
    unsigned: bool,
    quad: bool,
    rd: usize,
    rm: usize,
) -> u32 {
    0xf2800e10
        | (u32::from(unsigned) << 24)
        | ((64 - fraction) << 16)
        | (u32::from(to_integer) << 8)
        | (u32::from(quad) << 6)
        | ((rd as u32 & 15) << 12)
        | ((rd as u32 & 16) << 18)
        | (rm as u32 & 15)
        | ((rm as u32 & 16) << 1)
}
pub fn verify(
    mut execute: impl FnMut(u32, bool, [u32; 64]) -> (bool, [u32; 64], u32, u32, u32),
) -> usize {
    let samples = [
        0, 0x80000000, 1, 0xffffffff, 0x7fffffff, 0x3f000000, 0xbf000000, 0x3f800000, 0xbf800000,
        0x3f7fffff, 0x7f800000, 0xff800000, 0x7fc00000, 0x7f800001, 0x00000001, 0x80000001,
        0x00800000, 0x4f000000, 0xcf000000, 0x4f800000,
    ];
    let mut count = 0;
    for fraction in 1..=32 {
        for to_integer in [false, true] {
            for unsigned in [false, true] {
                for quad in [false, true] {
                    for thumb in [false, true] {
                        for pair in 0..3 {
                            let (rd, rm) = match (quad, pair) {
                                (true, 0) => (8, 8),
                                (true, 1) => (22, 20),
                                (true, _) => (30, 28),
                                (false, 0) => (8, 8),
                                (false, 1) => (21, 20),
                                _ => (31, 29),
                            };
                            for group in samples.chunks(4) {
                                let mut initial = [0x5a1122a5u32; 64];
                                let mut input = [0u32; 4];
                                for lane in 0..if quad { 4 } else { 2 } {
                                    input[lane] = group[lane];
                                    initial[rm * 2 + lane] = input[lane];
                                }
                                let word =
                                    instruction(fraction, to_integer, unsigned, quad, rd, rm);
                                let (normal, actual, flags, cpsr, advanced) =
                                    execute(word, thumb, initial);
                                assert!(normal, "instruction {word:08x} thumb={thumb}");
                                assert_eq!(advanced, 4);
                                assert_eq!(cpsr, 0xa00f0010 | if thumb { 32 } else { 0 });
                                assert_eq!(flags & !0x9f, 0x08c00000);
                                for register in 0..64 {
                                    if !(rd * 2..rd * 2 + if quad { 4 } else { 2 })
                                        .contains(&register)
                                    {
                                        assert_eq!(actual[register], initial[register]);
                                    }
                                }
                                #[cfg(target_arch = "aarch64")]
                                {
                                    let (expected, expected_flags) =
                                        oracle(fraction, to_integer, unsigned, input);
                                    assert_eq!(&actual[rd*2..rd*2+if quad {4} else {2}],&expected[..if quad {4} else {2}],
                        "fraction={fraction} to_int={to_integer} unsigned={unsigned} q={quad} thumb={thumb} input={input:08x?}");
                                    assert_eq!(
                                        flags & 0x9f,
                                        expected_flags,
                                        "flags word={word:08x} input={input:08x?}"
                                    );
                                }
                                count += 1;
                            }
                        }
                    }
                }
            }
        }
    }
    // Architecture constants independent of the implementation: U32/2^32.
    let mut initial = [0u32; 64];
    initial[16..20].copy_from_slice(&[0, 0x80000000, 0xffffffff, 1]);
    let (normal, actual, flags, _, _) = execute(0xf3a08e58, false, initial);
    assert!(normal);
    assert_eq!(&actual[16..20], &[0, 0x3f000000, 0x3f800000, 0x2f800000]);
    assert_eq!(flags & 0x9f, 0x10);
    for (rd, rm) in [(1, 0), (0, 1)] {
        let (normal, actual, flags, _, _) =
            execute(instruction(16, false, false, true, rd, rm), false, initial);
        assert!(!normal);
        assert_eq!(actual, initial);
        assert_eq!(flags, 0x08c00000);
    }
    count
}
