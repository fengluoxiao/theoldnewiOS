use oldnewios_cpu_tests::{
    cpu::{Cpu, CpuContext, CpuState},
    mem::Mem,
};
fn encode(base: u32, rd: usize, rn: usize, rm: usize) -> u32 {
    base | ((rd as u32 & 15) << 12)
        | ((rd as u32 & 16) << 18)
        | ((rn as u32 & 15) << 16)
        | ((rn as u32 & 16) << 3)
        | (rm as u32 & 15)
        | ((rm as u32 & 16) << 1)
}
fn step(mut word: u32, thumb: bool, initial: [u32; 64]) -> (CpuState, CpuContext) {
    if thumb {
        word = word & 0xffffff
            | if word & 0x1000000 == 0 {
                0xef000000
            } else {
                0xff000000
            };
    }
    let mut mem = Mem::new();
    mem.load(
        0x1000,
        &if thumb { word.rotate_left(16) } else { word }.to_le_bytes(),
    );
    let mut cpu = Cpu::new(Some(&mut mem));
    let mut ctx = CpuContext::new();
    ctx.extregs = initial;
    ctx.regs[15] = 0x1000;
    ctx.cpsr = 0xa00f0010 | if thumb { 32 } else { 0 };
    // SIMD must ignore these guest rounding/FZ/DN controls while preserving them.
    ctx.fpscr = 0x08c00000;
    cpu.swap_context(&mut ctx);
    let state = cpu.run_or_step(&mut mem, None);
    cpu.swap_context(&mut ctx);
    (state, ctx)
}

#[cfg(target_arch = "aarch64")]
fn native(kind: u32, a: [u32; 2], b: [u32; 2]) -> ([u32; 2], u32) {
    let mut out = [0; 2];
    let flags: u64;
    // A64 instructions are an independent hardware oracle. The entire FPCR
    // scope and operation are one asm block, so compiler FP motion cannot
    // change rounding or exception capture. Restore the host state afterwards.
    macro_rules! operation {($($instruction:literal),+)=>{{unsafe {
        let old_fpcr:u64;let old_fpsr:u64;
        std::arch::asm!(
            "mrs {old_fpcr}, fpcr", "mrs {old_fpsr}, fpsr",
            "msr fpcr, {standard}", "msr fpsr, xzr",
            "ldr d0, [{a}]", "ldr d1, [{b}]",
            $($instruction),+,
            "str d2, [{out}]", "mrs {flags}, fpsr",
            "msr fpcr, {old_fpcr}", "msr fpsr, {old_fpsr}",
            old_fpcr=out(reg) old_fpcr,old_fpsr=out(reg) old_fpsr,
            flags=out(reg) flags,standard=in(reg) 0x03000000u64,
            a=in(reg) a.as_ptr(),b=in(reg) b.as_ptr(),out=in(reg) out.as_mut_ptr(),
            out("v0") _,out("v1") _,out("v2") _,out("v3") _,options(nostack));
        let _=(old_fpcr,old_fpsr);
    }}}}
    match kind {
        0 => operation!("faddp v2.2s, v0.2s, v1.2s"),
        1 => operation!("fmaxp v2.2s, v0.2s, v1.2s"),
        2 => operation!("fminp v2.2s, v0.2s, v1.2s"),
        3 => operation!("frecpe v2.2s, v0.2s"),
        4 => operation!("frsqrte v2.2s, v0.2s"),
        5 => operation!("urecpe v2.2s, v0.2s"),
        6 => operation!("ursqrte v2.2s, v0.2s"),
        // ARMv7 steps are non-fused. FRECPS/FRSQRTS would test different
        // semantics. Exclude infinity*zero here; those special cases have
        // explicit architecture-value assertions below.
        7 => operation!(
            "fmul v0.2s, v0.2s, v1.2s",
            "fmov v2.2s, #2.0",
            "fsub v2.2s, v2.2s, v0.2s"
        ),
        8 => operation!(
            "fmul v0.2s, v0.2s, v1.2s",
            "fcvtl v0.2d, v0.2s",
            "fmov v2.2d, #3.0",
            "fsub v2.2d, v2.2d, v0.2d",
            "fmov v3.2d, #0.5",
            "fmul v2.2d, v2.2d, v3.2d",
            "fcvtn v2.2s, v2.2d"
        ),
        _ => unreachable!(),
    }
    (out, flags as u32 & 0x9f)
}

#[test]
fn pairwise_float_states_aliases_special_values_and_exceptions() {
    let cases = [
        (
            [0x3f800000, 0x40000000, 0x40800000, 0xc0000000],
            [
                [0x40400000, 0x40000000],
                [0x40000000, 0x40800000],
                [0x3f800000, 0xc0000000],
            ],
            [0, 0, 0],
        ),
        (
            [0, 0x80000000, 0x80000000, 0],
            [[0, 0], [0, 0], [0x80000000, 0x80000000]],
            [0, 0, 0],
        ),
        (
            [0x7fc01234, 0x3f800000, 0x7f801234, 0x40000000],
            [[0x7fc00000; 2]; 3],
            [1, 1, 1],
        ),
        (
            [1, 0x80000001, 0x80000000, 0],
            [[0, 0], [0, 0x00000000], [0x80000000, 0x80000000]],
            [0x80; 3],
        ),
        (
            [0x7f7fffff, 0x7f7fffff, 0x800000, 0x80800001],
            [
                [0x7f800000, 0x80000000],
                [0x7f7fffff, 0x800000],
                [0x7f7fffff, 0x80800001],
            ],
            [0x1c, 0, 0],
        ),
    ];
    for thumb in [false, true] {
        for (input, results, flags) in cases {
            for kind in 0..3 {
                for rd in [0usize, 8, 20, 31] {
                    let mut regs = [0x5a5a5a5a; 64];
                    regs[..2].copy_from_slice(&input[..2]);
                    regs[16..18].copy_from_slice(&input[2..]);
                    let base = [0xf3000d00, 0xf3000f00, 0xf3200f00][kind];
                    let (state, ctx) = step(encode(base, rd, 0, 8), thumb, regs);
                    assert!(matches!(state, CpuState::Normal));
                    assert_eq!(&ctx.extregs[rd * 2..rd * 2 + 2], &results[kind]);
                    assert_eq!(ctx.fpscr, 0x08c00000 | flags[kind]);
                    assert_eq!(ctx.regs[15], 0x1004);
                    for i in 0..64 {
                        if !(rd * 2..rd * 2 + 2).contains(&i) {
                            assert_eq!(ctx.extregs[i], regs[i]);
                        }
                    }
                    #[cfg(target_arch = "aarch64")]
                    assert_eq!(
                        native(
                            kind as u32,
                            input[..2].try_into().unwrap(),
                            input[2..].try_into().unwrap()
                        ),
                        (results[kind], flags[kind])
                    );
                }
            }
        }
    }
}

#[test]
fn estimates_cover_exponents_all_table_buckets_and_native_oracle() {
    let mut inputs = vec![
        0, 0x80000000, 1, 0x80000001, 0x7f800000, 0xff800000, 0x7fc00000, 0x7f800001,
    ];
    for exponent in 1..255 {
        for bucket in 0..256 {
            for sign in [0, 0x80000000] {
                inputs.push(
                    sign | (exponent << 23)
                        | (bucket << 15)
                        | if bucket & 1 == 0 { 0 } else { 0x7fff },
                );
            }
        }
    }
    for kind in 0..4 {
        for (index, &input) in inputs.iter().enumerate() {
            let mut regs = [0x11223344; 64];
            regs[40..44].fill(input);
            let quad = index & 1 != 0;
            let thumb = index & 2 != 0;
            let rd = if index & 4 != 0 { 20 } else { 30 };
            let word = encode(
                [0xf3bb0500, 0xf3bb0580, 0xf3bb0400, 0xf3bb0480][kind] | if quad { 64 } else { 0 },
                rd,
                0,
                20,
            );
            let (state, ctx) = step(word, thumb, regs);
            assert!(matches!(state, CpuState::Normal));
            let result = ctx.extregs[rd * 2];
            assert!(ctx.extregs[rd * 2..rd * 2 + if quad { 4 } else { 2 }]
                .iter()
                .all(|&v| v == result));
            assert_eq!(ctx.fpscr & !0x9f, 0x08c00000);
            #[cfg(target_arch = "aarch64")]
            {
                let (expected, flags) = native(kind as u32 + 3, [input; 2], [0; 2]);
                assert_eq!(result, expected[0], "kind={kind} input={input:08x}");
                assert_eq!(ctx.fpscr & 0x9f, flags, "kind={kind} input={input:08x}");
            }
            if kind < 2 && (input & 0x7fffffff) > 0 && (input & 0x7fffffff) < 0x800000 {
                assert_eq!(result, (input & 0x80000000) | 0x7f800000);
                assert_eq!(ctx.fpscr & 0x9f, 0x82);
            }
            if kind == 0 && input == 0x3f800000 {
                assert_eq!(result, 0x3f7f8000);
            }
        }
    }
}

#[test]
fn reciprocal_steps_round_product_and_handle_zero_infinity_without_invalid() {
    for thumb in [false, true] {
        for quad in [false, true] {
            for sqrt in [false, true] {
                let mut regs = [0; 64];
                regs[0] = 0x7f800000;
                regs[1] = 0;
                regs[2] = 0xff800000;
                regs[3] = 0x80000000;
                regs[16] = 0;
                regs[17] = 0xff800000;
                regs[18] = 0x80000000;
                regs[19] = 0x7f800000;
                let base = if sqrt { 0xf2200f10 } else { 0xf2000f10 };
                let (state, ctx) = step(
                    encode(base | if quad { 64 } else { 0 }, 0, 0, 8),
                    thumb,
                    regs,
                );
                assert!(matches!(state, CpuState::Normal));
                assert_eq!(
                    &ctx.extregs[..if quad { 4 } else { 2 }],
                    &vec![if sqrt { 0x3fc00000 } else { 0x40000000 }; if quad { 4 } else { 2 }]
                );
                assert_eq!(ctx.fpscr, 0x08c00000);
            }
        }
    }
    let mut random = 0x5eed1234u32;
    for case in 0..4096 {
        for sqrt in [false, true] {
            let mut regs = [0; 64];
            for index in [0, 1, 2, 3, 16, 17, 18, 19] {
                random = random.wrapping_mul(1664525).wrapping_add(1013904223);
                // Wide finite exponent range includes overflow and underflow.
                regs[index] = (random & 0x807fffff) | (((random >> 24) % 254 + 1) << 23);
            }
            let base = if sqrt { 0xf2200f10 } else { 0xf2000f10 };
            let (state, ctx) = step(encode(base | 64, 0, 0, 8), case & 1 != 0, regs);
            assert!(matches!(state, CpuState::Normal));
            assert_eq!(ctx.regs[15], 0x1004);
            #[cfg(target_arch = "aarch64")]
            {
                let mut flags = 0;
                for i in [0, 2] {
                    let (expected, f) = native(
                        if sqrt { 8 } else { 7 },
                        regs[i..i + 2].try_into().unwrap(),
                        regs[16 + i..18 + i].try_into().unwrap(),
                    );
                    assert_eq!(&ctx.extregs[i..i + 2], &expected, "sqrt={sqrt} case={case}");
                    flags |= f;
                }
                assert_eq!(ctx.fpscr & 0x9f, flags, "sqrt={sqrt} case={case}");
            }
        }
    }
}

#[test]
fn vector_float_reads_all_operands_before_overlapping_destinations() {
    let mut regs = [0; 64];
    regs[0..4].copy_from_slice(&[0x3f800000, 0x40000000, 0x40800000, 0x41000000]);
    // D0 aliases the low half of source Q0; D1 aliases its high half.
    for thumb in [false, true] {
        let (state, ctx) = step(encode(0xf2000d40, 0, 0, 0), thumb, regs);
        assert!(matches!(state, CpuState::Normal));
        assert_eq!(
            &ctx.extregs[..4],
            &[0x40000000, 0x40800000, 0x41000000, 0x41800000]
        );
    }
}
