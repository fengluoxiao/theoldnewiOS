use oldnewios_cpu_tests::{
    cpu::{Cpu, CpuContext, CpuState},
    mem::Mem,
};

#[test]
fn legacy_odd_word_multiple_transfers_preserve_padding_and_writeback() {
    let mut cases = 0;
    for thumb in [false, true] {
        for load in [false, true] {
            for up in [false, true] {
                for writeback in [false, true] {
                    if !up && !writeback {
                        continue;
                    } // P=1,W=0 is VLDR/VSTR.
                    for first in [0u32, 8, 16, 31] {
                        for count in [1u32, 8, 16] {
                            if first + count > 32 {
                                continue;
                            }
                            for odd in [0u32, 1] {
                                for base_register in [0usize, 13] {
                                    let words = count * 2 + odd;
                                    let instruction = 0xec00_0b00
                                        | (u32::from(!up) << 24)
                                        | (u32::from(up) << 23)
                                        | ((first & 16) << 18)
                                        | (u32::from(writeback) << 21)
                                        | (u32::from(load) << 20)
                                        | ((base_register as u32) << 16)
                                        | ((first & 15) << 12)
                                        | words;
                                    let mut memory = Mem::new();
                                    let encoding = if thumb {
                                        instruction.rotate_left(16)
                                    } else {
                                        instruction
                                    };
                                    memory.load(0x1000, &encoding.to_le_bytes());
                                    memory.bytes[0x3e00..0x4200].fill(0xcc);
                                    let start = if up {
                                        0x4000
                                    } else {
                                        0x4000 - words as usize * 4
                                    };
                                    let mut context = CpuContext::new();
                                    for (i, value) in context.extregs.iter_mut().enumerate() {
                                        *value = 0x7ff0_0123u32.wrapping_add(i as u32 * 0x10201);
                                    }
                                    let original = context.extregs;
                                    if load {
                                        for i in 0..count as usize * 2 {
                                            memory.load(
                                                start + i * 4,
                                                &(0x12345678u32 + i as u32).to_le_bytes(),
                                            );
                                        }
                                    }
                                    context.regs[base_register] = 0x4000;
                                    context.regs[15] = 0x1000;
                                    context.cpsr =
                                        0xa0000010 | if thumb { Cpu::CPSR_THUMB } else { 0 };
                                    context.fpscr = 0x08000000;
                                    let mut cpu = Cpu::new(Some(&mut memory));
                                    cpu.swap_context(&mut context);
                                    assert!(
                                        matches!(
                                            cpu.run_or_step(&mut memory, None),
                                            CpuState::Normal
                                        ),
                                        "{instruction:08x}"
                                    );
                                    cpu.swap_context(&mut context);
                                    for i in 0..64 {
                                        let wanted = if load
                                            && (first as usize * 2..(first + count) as usize * 2)
                                                .contains(&i)
                                        {
                                            0x12345678 + (i - first as usize * 2) as u32
                                        } else {
                                            original[i]
                                        };
                                        assert_eq!(
                                            context.extregs[i], wanted,
                                            "{instruction:08x}, s{i}"
                                        );
                                    }
                                    if !load {
                                        for i in 0..count as usize * 2 {
                                            assert_eq!(
                                                &memory.bytes[start + i * 4..start + i * 4 + 4],
                                                &original[first as usize * 2 + i].to_le_bytes()
                                            );
                                        }
                                    }
                                    assert_eq!(&memory.bytes[start - 4..start], &[0xcc; 4]);
                                    assert_eq!(
                                        &memory.bytes[start + count as usize * 8
                                            ..start + count as usize * 8 + 4],
                                        &[0xcc; 4]
                                    );
                                    let expected = if writeback {
                                        if up {
                                            0x4000 + words * 4
                                        } else {
                                            0x4000 - words * 4
                                        }
                                    } else {
                                        0x4000
                                    };
                                    assert_eq!(context.regs[base_register], expected);
                                    assert_eq!(context.regs[15], 0x1004);
                                    assert_eq!(context.fpscr, 0x08000000);
                                    cases += 1;
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    assert_eq!(cases, 480);
}
