use oldnewios_cpu_tests::{
    cpu::{Cpu, CpuContext, CpuState},
    mem::Mem,
};
fn run(word: u32, thumb: bool, source: u32, initial_q: bool) -> CpuContext {
    let mut mem = Mem::new();
    mem.load(
        0x1000,
        &if thumb { word.rotate_left(16) } else { word }.to_le_bytes(),
    );
    let mut cpu = Cpu::new(Some(&mut mem));
    let mut ctx = CpuContext::new();
    ctx.regs = [0x55555555; 16];
    ctx.regs[3] = source;
    ctx.regs[15] = 0x1000;
    ctx.cpsr = 0xa0050010 | if thumb { 32 } else { 0 } | if initial_q { 1 << 27 } else { 0 };
    ctx.fpscr = 0x12345678;
    cpu.swap_context(&mut ctx);
    let result = cpu.run_or_step(&mut mem, None);
    cpu.swap_context(&mut ctx);
    assert!(matches!(result, CpuState::Normal), "{word:08x} {result:?}");
    assert_eq!(ctx.fpscr, 0x12345678);
    assert_eq!(ctx.regs[15], 0x1004);
    assert_eq!(
        ctx.cpsr & !(1 << 27),
        0xa0050010 | if thumb { 32 } else { 0 }
    );
    ctx
}
fn opcode(
    thumb: bool,
    unsigned: bool,
    half: bool,
    width: u32,
    asr: bool,
    amount: u32,
    alias: bool,
) -> u32 {
    let sat = width - u32::from(!unsigned);
    let dest = if alias { 3 } else { 9 };
    if thumb {
        0xf3000000
            | ((unsigned as u32) << 23)
            | (((asr || half) as u32) << 21)
            | (3 << 16)
            | (dest << 8)
            | ((amount >> 2) << 12)
            | ((amount & 3) << 6)
            | sat
    } else {
        0xe6a00000
            | ((unsigned as u32) << 22)
            | (sat << 16)
            | (dest << 12)
            | 3
            | if half {
                0xf30
            } else {
                0x10 | ((asr as u32) << 6) | ((amount & 31) << 7)
            }
    }
}
#[test]
fn signed_unsigned_full_widths_shifts_aliases_and_sticky_q() {
    let inputs: [u32; 10] = [
        0, 1, 127, 128, 255, 256, 0x7fffffff, 0x80000000, 0xffffffff, 0x8001007f,
    ];
    for thumb in [false, true] {
        for unsigned in [false, true] {
            for encoded in 0..32 {
                let width = encoded + u32::from(!unsigned);
                for asr in [false, true] {
                    for amount in 0..=if asr && !thumb { 32 } else { 31 } {
                        if asr && amount == 0 {
                            continue;
                        }
                        for source in inputs {
                            for alias in [false, true] {
                                for initial_q in [false, true] {
                                    let shifted = if asr {
                                        ((source as i32 as i64) >> amount) as i32
                                    } else {
                                        source.wrapping_shl(amount) as i32
                                    };
                                    let min = if unsigned { 0 } else { -(1i64 << (width - 1)) };
                                    let max = if unsigned {
                                        (1i64 << width) - 1
                                    } else {
                                        (1i64 << (width - 1)) - 1
                                    };
                                    // Bounds and signed input interpretation are independent of the
                                    // decoder. Include shifts that wrap before saturation.
                                    let value = (shifted as i64).clamp(min, max);
                                    let ctx = run(
                                        opcode(thumb, unsigned, false, width, asr, amount, alias),
                                        thumb,
                                        source,
                                        initial_q,
                                    );
                                    let dest = if alias { 3 } else { 9 };
                                    assert_eq!(ctx.regs[dest], value as u32);
                                    assert_eq!(
                                        ctx.cpsr & (1 << 27) != 0,
                                        initial_q || value != shifted as i64
                                    );
                                    for r in 0..15 {
                                        if r != dest && r != 3 {
                                            assert_eq!(ctx.regs[r], 0x55555555);
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
#[test]
fn halfword_saturation_treats_each_lane_as_signed_and_keeps_both_lanes() {
    for thumb in [false, true] {
        for unsigned in [false, true] {
            for encoded in 0..16 {
                let width = encoded + u32::from(!unsigned);
                for source in [
                    0u32, 0x00010000, 0x7fff8000, 0xffff00ff, 0x0080007f, 0x80008000,
                ] {
                    for alias in [false, true] {
                        let min = if unsigned { 0 } else { -(1i64 << (width - 1)) };
                        let max = if unsigned {
                            (1i64 << width) - 1
                        } else {
                            (1i64 << (width - 1)) - 1
                        };
                        let mut expected = 0;
                        let mut q = false;
                        for lane in 0..2 {
                            let value = ((source >> (lane * 16)) as i16) as i64;
                            let clipped = value.clamp(min, max);
                            expected |= ((clipped as u32) & 0xffff) << (lane * 16);
                            q |= clipped != value;
                        }
                        let ctx = run(
                            opcode(thumb, unsigned, true, width, false, 0, alias),
                            thumb,
                            source,
                            false,
                        );
                        assert_eq!(ctx.regs[if alias { 3 } else { 9 }], expected);
                        assert_eq!(ctx.cpsr & (1 << 27) != 0, q);
                    }
                }
            }
        }
    }
}
#[test]
fn arm_condition_failure_does_not_change_data_or_q() {
    // EQ with Z clear must not execute even though the input would saturate.
    let word = opcode(false, true, false, 8, false, 0, true) & 0x0fffffff;
    let ctx = run(word, false, 0xffffffff, false);
    assert_eq!(ctx.regs[3], 0xffffffff);
    assert_eq!(ctx.cpsr & (1 << 27), 0);
}
