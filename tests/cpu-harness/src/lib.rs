//! Runs the production interpreter and adapter with bounded test memory.
//! No SDK, SDL, guest firmware, executable mappings, or JIT oracle is used.
#![allow(dead_code)]

macro_rules! echo {
    ($($arg:tt)*) => { eprintln!($($arg)*) };
}

pub mod abi {
    #[derive(Clone, Copy, Debug, PartialEq, Eq)]
    pub struct GuestFunction(u32);
    impl GuestFunction {
        pub fn from_addr_and_thumb_flag(address: u32, thumb: bool) -> Self {
            Self((address & !1) | u32::from(thumb))
        }
        pub fn from_addr_with_thumb_bit(address: u32) -> Self {
            Self(address)
        }
        pub fn addr_without_thumb_bit(self) -> u32 {
            self.0 & !1
        }
        pub fn addr_with_thumb_bit(self) -> u32 {
            self.0
        }
        pub fn is_thumb(self) -> bool {
            self.0 & 1 != 0
        }
    }
}

pub mod mem {
    use std::marker::PhantomData;
    pub type GuestUSize = u32;
    pub struct Ptr<T> {
        bits: u32,
        marker: PhantomData<T>,
    }
    pub type ConstVoidPtr = Ptr<()>;
    impl<T> Ptr<T> {
        pub fn from_bits(bits: u32) -> Self {
            Self {
                bits,
                marker: PhantomData,
            }
        }
    }
    pub struct Mem {
        pub bytes: Vec<u8>,
    }
    impl Mem {
        pub fn new() -> Self {
            Self {
                bytes: vec![0; 65536],
            }
        }
        pub fn null_segment_size(&self) -> u32 {
            4096
        }
        pub fn get_bytes_fallible(&self, addr: ConstVoidPtr, count: u32) -> Option<&[u8]> {
            let start = addr.bits as usize;
            self.bytes.get(start..start.checked_add(count as usize)?)
        }
        pub fn get_bytes_fallible_mut(
            &mut self,
            addr: ConstVoidPtr,
            count: u32,
        ) -> Option<&mut [u8]> {
            let start = addr.bits as usize;
            self.bytes
                .get_mut(start..start.checked_add(count as usize)?)
        }
        pub fn load(&mut self, address: usize, bytes: &[u8]) {
            self.bytes[address..address + bytes.len()].copy_from_slice(bytes);
        }
    }
}

#[path = "../../../runtime/src/cpu.rs"]
pub mod cpu;

#[cfg(test)]
mod tests {
    use super::abi::GuestFunction;
    use super::cpu::{Cpu, CpuContext, CpuError, CpuState};
    use super::mem::Mem;

    fn arm(words: &[u32]) -> (Mem, Cpu) {
        let mut mem = Mem::new();
        let bytes: Vec<u8> = words.iter().flat_map(|word| word.to_le_bytes()).collect();
        mem.load(0x1000, &bytes);
        let mut cpu = Cpu::new(Some(&mut mem));
        cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1000));
        (mem, cpu)
    }

    #[test]
    fn signed_high_multiply_accumulate_subtract_and_round_match_independent_arm() {
        let cases: &[(u32, u32, [u32; 3], u32)] = include!("signed_high_multiply_oracle.inc");
        for &(arm_instruction, thumb_instruction, values, result) in cases {
            let rd = ((arm_instruction >> 16) & 15) as usize;
            let ra = ((arm_instruction >> 12) & 15) as usize;
            let rm = ((arm_instruction >> 8) & 15) as usize;
            let rn = (arm_instruction & 15) as usize;
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[arm_instruction]);
                let mut context = CpuContext::new();
                context.regs.fill(0x5a5a5a5a);
                context.regs[15] = 0x1000;
                context.regs[rn] = values[0];
                context.regs[rm] = values[1];
                if ra != 15 {
                    context.regs[ra] = values[2];
                }
                context.cpsr = 0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 };
                let mut expected = context.regs;
                expected[rd] = result;
                expected[15] = 0x1004;
                if thumb {
                    mem.load(
                        0x1000,
                        &[
                            ((thumb_instruction >> 16) as u16).to_le_bytes(),
                            (thumb_instruction as u16).to_le_bytes(),
                        ]
                        .concat(),
                    );
                }
                cpu.swap_context(&mut context);
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                cpu.swap_context(&mut context);
                assert_eq!(
                    context.regs, expected,
                    "{arm_instruction:08x}, thumb={thumb}, {values:08x?}"
                );
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
            }
        }
    }

    #[test]
    fn arm_conditional_loop_and_svc() {
        // sum(1..=10), using SUBS + BNE; then stop at the HLE trap.
        let (mut mem, mut cpu) = arm(&[
            0xe3a00000, 0xe3a0100a, 0xe0800001, 0xe2511001, 0x1afffffc, 0xef000007,
        ]);
        let mut budget = 100;
        assert!(matches!(
            cpu.run_or_step(&mut mem, Some(&mut budget)),
            CpuState::Svc(7)
        ));
        assert_eq!(cpu.regs()[0], 55);
        assert_eq!(cpu.regs()[15], 0x1018);
        assert!(budget < 100 && budget > 0);
    }

    #[test]
    fn hle_return_value_resumes_guest_after_svc() {
        let (mut mem, mut cpu) = arm(&[0xef000001, 0xe2800002, 0xef000002]);
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Svc(1)));
        cpu.regs_mut()[0] = 40;
        let mut budget = 10;
        assert!(matches!(
            cpu.run_or_step(&mut mem, Some(&mut budget)),
            CpuState::Svc(2)
        ));
        assert_eq!(cpu.regs()[0], 42);
    }

    #[test]
    fn thumb_arithmetic_and_svc() {
        let (mut mem, mut cpu) = arm(&[]);
        mem.load(0x2000, &[0x05, 0x20, 0x03, 0x30, 0x09, 0xdf]);
        cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x2001));
        let mut budget = 10;
        assert!(matches!(
            cpu.run_or_step(&mut mem, Some(&mut budget)),
            CpuState::Svc(9)
        ));
        assert_eq!(cpu.regs()[0], 8);
        assert_eq!(cpu.pc_with_thumb_bit().addr_with_thumb_bit(), 0x2007);
    }

    #[test]
    fn thumb2_movw_has_correct_halfword_order() {
        let (mut mem, mut cpu) = arm(&[]);
        // MOVW r0,#0x1234 (F241 2034), then SVC #3.
        mem.load(0x2000, &[0x41, 0xf2, 0x34, 0x20, 0x03, 0xdf]);
        cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x2001));
        let mut budget = 10;
        assert!(matches!(
            cpu.run_or_step(&mut mem, Some(&mut budget)),
            CpuState::Svc(3)
        ));
        assert_eq!(cpu.regs()[0], 0x1234);
    }

    #[test]
    fn arm_thumb_interworking_and_return() {
        let (mut mem, mut cpu) = arm(&[0xe12fff11, 0xef000004]); // BX r1; SVC #4
        mem.load(0x2000, &[0x2a, 0x20, 0x70, 0x47]); // MOVS r0,#42; BX lr
        cpu.regs_mut()[1] = 0x2001;
        cpu.regs_mut()[14] = 0x1004;
        let mut budget = 10;
        assert!(matches!(
            cpu.run_or_step(&mut mem, Some(&mut budget)),
            CpuState::Svc(4)
        ));
        assert_eq!(cpu.regs()[0], 42);
        assert_eq!(cpu.cpsr() & Cpu::CPSR_THUMB, 0);
    }

    #[test]
    fn zero_budget_does_not_execute_guest_code() {
        let (mut mem, mut cpu) = arm(&[0xe3a0002a]);
        let mut budget = 0;
        assert!(matches!(
            cpu.run_or_step(&mut mem, Some(&mut budget)),
            CpuState::Normal
        ));
        assert_eq!(cpu.regs()[0], 0);
        assert_eq!(cpu.regs()[15], 0x1000);
    }

    #[test]
    fn null_data_and_invalid_fetch_report_memory_errors() {
        let (mut mem, mut cpu) = arm(&[0xe5910000]); // LDR r0,[r1], with r1=0.
        assert!(matches!(
            cpu.run_or_step(&mut mem, None),
            CpuState::Error(CpuError::MemoryError)
        ));
        cpu.regs_mut()[15] = 0xfffffff0;
        assert!(matches!(
            cpu.run_or_step(&mut mem, None),
            CpuState::Error(CpuError::MemoryError)
        ));
    }

    #[test]
    fn guest_store_is_visible_to_host() {
        let (mut mem, mut cpu) = arm(&[0xe5810000, 0xe5912000, 0xef000005]);
        cpu.regs_mut()[0] = 0x12345678;
        cpu.regs_mut()[1] = 0x3000;
        let mut budget = 10;
        assert!(matches!(
            cpu.run_or_step(&mut mem, Some(&mut budget)),
            CpuState::Svc(5)
        ));
        assert_eq!(cpu.regs()[2], 0x12345678);
        assert_eq!(&mem.bytes[0x3000..0x3004], &[0x78, 0x56, 0x34, 0x12]);
    }

    #[test]
    fn vmov_core_single_covers_odd_registers_without_aliasing_high_doubles() {
        for thumb in [false, true] {
            for sn in 0..32 {
                // VMOV Sn,r0; VMOV r1,Sn. Bit 7 is the low register-number bit.
                let fields = ((sn / 2) << 16) | ((sn % 2) << 7);
                let (mut mem, mut cpu) =
                    arm(&[0xee000a10 | fields, 0xee101a10 | fields, 0xef000006]);
                if thumb {
                    let bytes: Vec<u8> = [0xee000a10_u32 | fields, 0xee101a10 | fields]
                        .iter()
                        .flat_map(|word| {
                            ((word >> 16) as u16)
                                .to_le_bytes()
                                .into_iter()
                                .chain((*word as u16).to_le_bytes())
                        })
                        .chain([0x06, 0xdf])
                        .collect();
                    mem.load(0x1000, &bytes);
                }
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.regs[0] = 0x41234567;
                context.cpsr = Cpu::CPSR_USER_MODE | if thumb { Cpu::CPSR_THUMB } else { 0 };
                context.extregs.fill(0xdeadbeef);
                cpu.swap_context(&mut context);
                let mut budget = 10;
                assert!(matches!(
                    cpu.run_or_step(&mut mem, Some(&mut budget)),
                    CpuState::Svc(6)
                ));
                assert_eq!(cpu.regs()[1], 0x41234567, "s{sn} readback");
                cpu.swap_context(&mut context);
                for (index, &value) in context.extregs.iter().enumerate() {
                    assert_eq!(
                        value,
                        if index == sn as usize {
                            0x41234567
                        } else {
                            0xdeadbeef
                        },
                        "s{sn}, word {index}"
                    );
                }
            }
        }
    }

    #[test]
    fn vmov_vector_elements_cover_signed_reads_and_preserving_lane_writes() {
        for thumb in [false, true] {
            for dn in [0u32, 15, 16, 24, 31] {
                for width in [8u32, 16, 32] {
                    for lane in 0..64 / width {
                        for unsigned in [false, true] {
                            if unsigned && width == 32 {
                                continue;
                            }
                            for read in [false, true] {
                                if !read && unsigned {
                                    continue;
                                }
                                let fields = ((dn & 15) << 16) | ((dn >> 4) << 7);
                                let element = match width {
                                    8 => (1 << 22) | ((lane >> 2) << 21) | ((lane & 3) << 5),
                                    16 => ((lane >> 1) << 21) | ((lane & 1) << 6) | (1 << 5),
                                    _ => lane << 21,
                                };
                                let instruction = 0xee00_0b10
                                    | fields
                                    | element
                                    | (u32::from(unsigned) << 23)
                                    | (u32::from(read) << 20);
                                let (mut mem, mut cpu) = arm(&[instruction, 0xef00_0006]);
                                if thumb {
                                    let mut bytes =
                                        ((instruction >> 16) as u16).to_le_bytes().to_vec();
                                    bytes.extend_from_slice(&(instruction as u16).to_le_bytes());
                                    bytes.extend_from_slice(&[6, 0xdf]);
                                    mem.load(0x1000, &bytes);
                                }
                                let seed = 0x80ff_7f01_fedc_ba98u64;
                                let core = 0xcdef_9182u32;
                                let mut context = CpuContext::new();
                                context.regs[15] = 0x1000;
                                context.regs[0] = core;
                                context.cpsr =
                                    Cpu::CPSR_USER_MODE | if thumb { Cpu::CPSR_THUMB } else { 0 };
                                context.extregs.fill(0x1234_5678);
                                context.extregs[2 * dn as usize] = seed as u32;
                                context.extregs[2 * dn as usize + 1] = (seed >> 32) as u32;
                                cpu.swap_context(&mut context);
                                let mut budget = 10;
                                assert!(
                                    matches!(
                                        cpu.run_or_step(&mut mem, Some(&mut budget)),
                                        CpuState::Svc(6)
                                    ),
                                    "instruction {instruction:08x}, thumb={thumb}"
                                );
                                cpu.swap_context(&mut context);
                                let mask = (1u64 << width) - 1;
                                let extracted = ((seed >> (lane * width)) & mask) as u32;
                                let expected_core = if !read {
                                    core
                                } else if unsigned || width == 32 {
                                    extracted
                                } else {
                                    ((extracted << (32 - width)) as i32 >> (32 - width)) as u32
                                };
                                assert_eq!(context.regs[0], expected_core, "{instruction:08x}");
                                let expected_d = if read {
                                    seed
                                } else {
                                    (seed & !(mask << (width * lane)))
                                        | ((u64::from(core) & mask) << (width * lane))
                                };
                                for (i, actual) in context.extregs.iter().copied().enumerate() {
                                    let expected = if i == 2 * dn as usize {
                                        expected_d as u32
                                    } else if i == 2 * dn as usize + 1 {
                                        (expected_d >> 32) as u32
                                    } else {
                                        0x1234_5678
                                    };
                                    assert_eq!(actual, expected, "{instruction:08x}, word {i}");
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn arm_extend_add_handles_rotation_sign_and_independent_lanes() {
        // SXTAB, SXTAH, UXTAB, UXTAH, SXTAB16, UXTAB16 and no-add aliases.
        let cases = [
            (0xe6a10472, 0x10, 0x00008000, 0xffffff90),
            (0xe6b10072, 0xfffffff0, 0x12348000, 0xffff7ff0),
            (0xe6e10072, 0xfffffff0, 0xabef0030, 0x20),
            (0xe6f10872, 0x20, 0xfff01234, 0x10010),
            (0xe6810072, 0x00010001, 0x008000ff, 0xff810000),
            (0xe6c10072, 0xfffffff0, 0x00020030, 0x00010020),
            (0xe68f0072, 0xdeadbeef, 0x00800001, 0xff800001),
            (0xe6cf0c72, 0xdeadbeef, 0x12345678, 0x00560012),
        ];
        for (insn, base, source, expected) in cases {
            let (mut mem, mut cpu) = arm(&[insn]);
            cpu.regs_mut()[1] = base;
            cpu.regs_mut()[2] = source;
            let flags = 0xa80f0010;
            cpu.set_cpsr(flags);
            assert!(
                matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal),
                "{insn:#x}"
            );
            assert_eq!(cpu.regs()[0], expected, "{insn:#x}");
            assert_eq!(cpu.cpsr(), flags);
            assert_eq!(cpu.regs()[15], 0x1004);
        }
    }

    #[test]
    fn arm_uxtah_accepts_guest_encoding_and_aliased_destinations() {
        // The first word is the actual previously unsupported guest encoding.
        let (mut mem, mut cpu) = arm(&[0xe6f9e072, 0xe6e12072, 0xe6a11072, 0xef000003]);
        cpu.regs_mut()[9] = 6;
        cpu.regs_mut()[1] = 0xfffffff0;
        cpu.regs_mut()[2] = 0x30;
        let mut budget = 10;
        assert!(matches!(
            cpu.run_or_step(&mut mem, Some(&mut budget)),
            CpuState::Svc(3)
        ));
        assert_eq!(cpu.regs()[14], 0x36);
        assert_eq!(cpu.regs()[2], 0x20); // Rd == Rm, read before write
        assert_eq!(cpu.regs()[1], 0x10); // Rd == Rn
    }

    #[test]
    fn neon_vdup_core_supports_element_sizes_high_registers_and_thumb() {
        let cases = [
            (0xeec09b10_u32, 0, 2, 0xefefefef_u32), // VDUP.8 d0,r9
            (0xeea09b30, 0, 4, 0xcdefcdef),         // VDUP.16 q0,r9
            (0xeee09b10, 0, 4, 0xefefefef),         // VDUP.8 q0,r9 (not FPSCR)
            (0xeea09b90, 32, 4, 0x89abcdef),        // actual guest VDUP.32 q8,r9
        ];
        for thumb in [false, true] {
            for (insn, first, words, expected) in cases {
                let (mut mem, mut cpu) = arm(&[insn]);
                if thumb {
                    mem.load(
                        0x1000,
                        &[
                            ((insn >> 16) as u16).to_le_bytes(),
                            (insn as u16).to_le_bytes(),
                        ]
                        .concat(),
                    );
                }
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.regs[9] = 0x89abcdef;
                context.cpsr = 0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 };
                context.extregs.fill(0xdeadbeef);
                context.fpscr = 0x01000000;
                cpu.swap_context(&mut context);
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                cpu.swap_context(&mut context);
                for (index, value) in context.extregs.iter().enumerate() {
                    assert_eq!(
                        *value,
                        if (first..first + words).contains(&index) {
                            expected
                        } else {
                            0xdeadbeef
                        }
                    );
                }
                assert_eq!(context.fpscr, 0x01000000);
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
            }
        }
    }

    #[test]
    fn neon_bitwise_distinguishes_xor_and_select_in_arm_and_thumb() {
        let expected = [
            0x00f02288, 0xf0008822, 0xfff0bbee, 0xf0ffeebb, 0xff009966, 0x5af033aa, 0x50fa22bb,
            0xf5a088ee,
        ];
        for thumb in [false, true] {
            for (operation, &result) in expected.iter().enumerate() {
                let u = (operation / 4) as u32;
                let op = (operation % 4) as u32;
                let mut insn = 0xf2010112 | (u << 24) | (op << 20);
                let (mut mem, mut cpu) = arm(&[insn]);
                if thumb {
                    insn = (insn & 0x00ffffff) | if u == 1 { 0xff000000 } else { 0xef000000 };
                    mem.load(
                        0x1000,
                        &[
                            ((insn >> 16) as u16).to_le_bytes(),
                            (insn as u16).to_le_bytes(),
                        ]
                        .concat(),
                    );
                }
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.cpsr = Cpu::CPSR_USER_MODE | if thumb { Cpu::CPSR_THUMB } else { 0 };
                context.extregs[..6].copy_from_slice(&[
                    0x55aa00ff, 0x55aa00ff, 0xf0f0aaaa, 0xf0f0aaaa, 0x0ff033cc, 0x0ff033cc,
                ]);
                cpu.swap_context(&mut context);
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                cpu.swap_context(&mut context);
                assert_eq!(&context.extregs[..2], &[result, result], "{insn:#x}");
                assert_eq!(
                    &context.extregs[2..6],
                    &[0xf0f0aaaa, 0xf0f0aaaa, 0x0ff033cc, 0x0ff033cc]
                );
            }
        }
    }

    #[test]
    fn neon_lane_widen_shift_narrow_and_unzip_pipeline() {
        let instructions = [
            0xf4a0083f_u32,
            0xf3880a10,
            0xf3904a10,
            0xf3ba8054,
            0xf2a18558,
            0xf3b68208,
            0xf3b2810a,
            0xf483880f,
        ];
        for thumb in [false, true] {
            let (mut mem, mut cpu) = arm(&[]);
            let mut code = Vec::new();
            for insn in instructions {
                if thumb {
                    let prefix = match insn >> 24 {
                        0xf4 => 0xf9,
                        0xf3 => 0xff,
                        _ => 0xef,
                    };
                    let insn = (insn & 0xffffff) | prefix << 24;
                    code.extend_from_slice(&((insn >> 16) as u16).to_le_bytes());
                    code.extend_from_slice(&(insn as u16).to_le_bytes());
                } else {
                    code.extend_from_slice(&insn.to_le_bytes());
                }
            }
            code.extend_from_slice(if thumb { &[7, 0xdf] } else { &[7, 0, 0, 0xef] });
            mem.load(0x1000, &code);
            mem.load(0x3000, &[0x10, 0x20, 0x80, 0xff]);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            context.regs[0] = 0x3000;
            context.regs[3] = 0x4000;
            context.cpsr = 0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 };
            context.extregs.fill(0xdeadbeef);
            cpu.swap_context(&mut context);
            let mut budget = 20;
            assert!(matches!(
                cpu.run_or_step(&mut mem, Some(&mut budget)),
                CpuState::Svc(7)
            ));
            assert_eq!(&mem.bytes[0x4000..0x4004], &[0, 0, 4, 6]);
            cpu.swap_context(&mut context);
            assert_eq!(&context.extregs[8..12], &[0x10, 0x20, 0x80, 0xff]);
            assert_eq!(
                context.cpsr,
                0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
            );
        }
    }

    #[test]
    fn neon_float_vector_multiply_accumulate_is_nonfused_and_preserves_aliases() {
        let cases: &[(u32, [u64; 2])] = include!("float_mac_oracle.inc");
        for &(instruction, expected) in cases {
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[instruction]);
                let mut context = CpuContext::new();
                let rd = (((instruction >> 12) & 15) | ((instruction >> 18) & 16)) as usize;
                context.regs[15] = 0x1000;
                context.cpsr = Cpu::CPSR_USER_MODE;
                for (base, values) in [
                    (rd, [1.0f32, 2.0, 3.0, 4.0]),
                    (4, [1.1, -2.25, 0.25, 1e-30]),
                    (10, [3.0, -4.0, 0.5, 1e-5]),
                ] {
                    for (i, value) in values.into_iter().enumerate() {
                        context.extregs[2 * base + i] = value.to_bits();
                    }
                }
                if thumb {
                    let encoded = 0xef000000 | (instruction & 0x00ffffff);
                    mem.load(
                        0x1000,
                        &[
                            ((encoded >> 16) as u16).to_le_bytes(),
                            (encoded as u16).to_le_bytes(),
                        ]
                        .concat(),
                    );
                    context.cpsr |= Cpu::CPSR_THUMB;
                }
                cpu.swap_context(&mut context);
                assert!(
                    matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal),
                    "{instruction:08x}"
                );
                cpu.swap_context(&mut context);
                for (i, value) in expected.into_iter().enumerate() {
                    let actual = u64::from(context.extregs[2 * (rd + i)])
                        | (u64::from(context.extregs[2 * (rd + i) + 1]) << 32);
                    assert_eq!(
                        actual,
                        value,
                        "{instruction:08x}, thumb={thumb}, d{}",
                        rd + i
                    );
                }
            }
        }
    }

    #[test]
    fn neon_structure_lane_and_replicate_memory_transfers_match_independent_arm() {
        let cases: &[(u32, [u64; 8], [u64; 8], u32)] = include!("memory_families_oracle.inc");
        for &(instruction, values, memory, base) in cases {
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[instruction]);
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.regs[2] = 0x4000;
                context.regs[3] = 37;
                context.cpsr = 0xa80f0010;
                context.fpscr = 0x08000010;
                let initial: Vec<u8> = (0..256).map(|i| (i * 11 + 9) as u8).collect();
                for (i, word) in initial.chunks_exact(4).enumerate() {
                    context.extregs[i] = u32::from_le_bytes(word.try_into().unwrap());
                }
                let rd = (((instruction >> 12) & 15) | ((instruction >> 18) & 16)) as usize;
                let mut expected = context.extregs;
                for (i, value) in values.into_iter().enumerate() {
                    expected[2 * (rd + i)] = value as u32;
                    expected[2 * (rd + i) + 1] = (value >> 32) as u32;
                }
                let initial_memory: Vec<u8> = (0..128).map(|i| (i * 7 + 3) as u8).collect();
                mem.load(0x4000, &initial_memory);
                let mut expected_memory = initial_memory;
                for (i, value) in memory.into_iter().enumerate() {
                    expected_memory[8 * i..8 * i + 8].copy_from_slice(&value.to_le_bytes());
                }
                if thumb {
                    let encoded = 0xf9000000 | (instruction & 0x00ffffff);
                    mem.load(
                        0x1000,
                        &[
                            ((encoded >> 16) as u16).to_le_bytes(),
                            (encoded as u16).to_le_bytes(),
                        ]
                        .concat(),
                    );
                    context.cpsr |= Cpu::CPSR_THUMB;
                }
                cpu.swap_context(&mut context);
                assert!(
                    matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal),
                    "{instruction:08x}, thumb={thumb}"
                );
                cpu.swap_context(&mut context);
                assert_eq!(
                    context.extregs, expected,
                    "{instruction:08x}, thumb={thumb}"
                );
                assert_eq!(
                    &mem.bytes[0x4000..0x4080],
                    expected_memory.as_slice(),
                    "memory {instruction:08x}, thumb={thumb}"
                );
                assert_eq!(
                    context.regs[2], base,
                    "base {instruction:08x}, thumb={thumb}"
                );
                assert_eq!(context.regs[3], 37);
                assert_eq!(context.fpscr, 0x08000010);
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
            }
        }
    }

    #[test]
    fn neon_shared_integer_families_and_float_comparisons_match_independent_arm() {
        let cases: &[(u32, usize, [u64; 2], u32)] = include!("integer_families_oracle.inc");
        let pattern = [
            0x80000000, 0x7fffffff, 0xffffffff, 0x01020304, 0x807fff01, 0x3f800000, 0x7fc12345,
            0x7f812345, 0x00000001, 0x80000001, 0x7f800000, 0xff800000, 0, 0x80008000, 0x7fff7fff,
            0xfedcba98,
        ];
        for &(instruction, seed, values, fpscr) in cases {
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[instruction]);
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.cpsr = 0xa80f0010;
                context.fpscr = 0x10 | (((seed & 1) as u32) << 27);
                for (i, value) in context.extregs.iter_mut().enumerate() {
                    *value = pattern[(i * 5 + seed) % 16];
                }
                let rd = (((instruction >> 12) & 15) | ((instruction >> 18) & 16)) as usize;
                let mut expected = context.extregs;
                for (i, value) in values.into_iter().enumerate() {
                    if rd + i < 32 {
                        expected[2 * (rd + i)] = value as u32;
                        expected[2 * (rd + i) + 1] = (value >> 32) as u32;
                    }
                }
                if thumb {
                    let encoded =
                        0xef000000 | ((instruction & 0x01000000) << 4) | (instruction & 0x00ffffff);
                    mem.load(
                        0x1000,
                        &[
                            ((encoded >> 16) as u16).to_le_bytes(),
                            (encoded as u16).to_le_bytes(),
                        ]
                        .concat(),
                    );
                    context.cpsr |= Cpu::CPSR_THUMB;
                }
                cpu.swap_context(&mut context);
                assert!(
                    matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal),
                    "{instruction:08x}, thumb={thumb}, seed={seed}"
                );
                cpu.swap_context(&mut context);
                assert_eq!(
                    context.extregs, expected,
                    "{instruction:08x}, thumb={thumb}, seed={seed}"
                );
                assert_eq!(
                    context.fpscr, fpscr,
                    "FPSCR {instruction:08x}, thumb={thumb}, seed={seed}"
                );
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
            }
        }
    }

    #[test]
    fn neon_permutations_match_independent_arm_for_all_sizes_and_register_banks() {
        let cases: &[(u32, [u64; 4])] = include!("permutation_oracle.inc");
        for &(instruction, expected) in cases {
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[instruction]);
                let mut context = CpuContext::new();
                let rd = (((instruction >> 12) & 15) | ((instruction >> 18) & 16)) as usize;
                let rm = ((instruction & 15) | ((instruction >> 1) & 16)) as usize;
                context.regs[15] = 0x1000;
                context.cpsr = 0xa80f0010;
                context.extregs[2 * rd..2 * rd + 4]
                    .copy_from_slice(&[0x03020100, 0x07060504, 0x0b0a0908, 0x0f0e0d0c]);
                context.extregs[2 * rm..2 * rm + 4]
                    .copy_from_slice(&[0x23222120, 0x27262524, 0x2b2a2928, 0x2f2e2d2c]);
                if thumb {
                    let encoded =
                        0xef000000 | ((instruction & 0x01000000) << 4) | (instruction & 0x00ffffff);
                    mem.load(
                        0x1000,
                        &[
                            ((encoded >> 16) as u16).to_le_bytes(),
                            (encoded as u16).to_le_bytes(),
                        ]
                        .concat(),
                    );
                    context.cpsr |= Cpu::CPSR_THUMB;
                }
                cpu.swap_context(&mut context);
                assert!(
                    matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal),
                    "{instruction:08x}, thumb={thumb}"
                );
                cpu.swap_context(&mut context);
                for (index, register) in [rd, rd + 1, rm, rm + 1].into_iter().enumerate() {
                    let value = u64::from(context.extregs[2 * register])
                        | (u64::from(context.extregs[2 * register + 1]) << 32);
                    assert_eq!(
                        value, expected[index],
                        "{instruction:08x}, thumb={thumb}, d{register}"
                    );
                }
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
            }
        }
    }

    #[test]
    fn neon_vector_swap_covers_d_q_high_registers_and_both_instruction_sets() {
        for (rd, rm, quad) in [
            (5u32, 7u32, false),
            (0, 31, false),
            (16, 30, true),
            (0, 2, true),
        ] {
            let instruction = 0xf3b20000
                | ((rd & 15) << 12)
                | ((rd >> 4) << 22)
                | (rm & 15)
                | ((rm >> 4) << 5)
                | (u32::from(quad) << 6);
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[instruction]);
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.cpsr = 0xa80f0010;
                for (index, value) in context.extregs.iter_mut().enumerate() {
                    *value = 0x12340000 | index as u32;
                }
                let mut expected = context.extregs;
                for i in 0..if quad { 4 } else { 2 } {
                    expected.swap(2 * rd as usize + i, 2 * rm as usize + i);
                }
                if thumb {
                    let encoded = (instruction & 0x00ffffff) | 0xff000000;
                    mem.load(
                        0x1000,
                        &[
                            ((encoded >> 16) as u16).to_le_bytes(),
                            (encoded as u16).to_le_bytes(),
                        ]
                        .concat(),
                    );
                    context.cpsr |= Cpu::CPSR_THUMB;
                }
                cpu.swap_context(&mut context);
                assert!(
                    matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal),
                    "{instruction:08x}"
                );
                cpu.swap_context(&mut context);
                assert_eq!(
                    context.extregs, expected,
                    "{instruction:08x}, thumb={thumb}"
                );
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
            }
        }
    }

    #[test]
    fn neon_register_comparison_masks_match_independent_arm_for_d_q_and_aliases() {
        let cases: &[(u32, [u64; 2])] = include!("compare_oracle.inc");
        for &(instruction, expected) in cases {
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[instruction]);
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.cpsr = 0xa80f0010;
                if thumb {
                    let encoded =
                        0xef000000 | ((instruction & 0x01000000) << 4) | (instruction & 0x00ffffff);
                    mem.load(
                        0x1000,
                        &[
                            ((encoded >> 16) as u16).to_le_bytes(),
                            (encoded as u16).to_le_bytes(),
                        ]
                        .concat(),
                    );
                    context.cpsr |= Cpu::CPSR_THUMB;
                }
                context.extregs[8..12]
                    .copy_from_slice(&[0xfedcba98, 0x80ff7f01, 0xffffffff, 0x80000000]);
                context.extregs[32..36]
                    .copy_from_slice(&[0xfedcba98, 0x80ff7f01, 0x80000000, 0x7fffffff]);
                cpu.swap_context(&mut context);
                assert!(
                    matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal),
                    "{instruction:08x}"
                );
                cpu.swap_context(&mut context);
                let rd = (((instruction >> 12) & 15) | ((instruction >> 18) & 16)) as usize;
                for (index, value) in expected.into_iter().enumerate() {
                    let actual = u64::from(context.extregs[2 * (rd + index)])
                        | (u64::from(context.extregs[2 * (rd + index) + 1]) << 32);
                    assert_eq!(
                        actual,
                        value,
                        "{instruction:08x}, thumb={thumb}, d{}",
                        rd + index
                    );
                }
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
            }
        }
    }

    #[test]
    fn neon_immediate_shift_accumulate_round_and_insert_match_independent_arm() {
        let cases: &[(u32, [u64; 2])] = include!("shift_oracle.inc");
        for &(instruction, expected) in cases {
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[instruction]);
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.cpsr = 0xa80f0010;
                context.fpscr = 0x08000000;
                if thumb {
                    let encoded =
                        0xef000000 | ((instruction & 0x01000000) << 4) | (instruction & 0x00ffffff);
                    mem.load(
                        0x1000,
                        &[
                            ((encoded >> 16) as u16).to_le_bytes(),
                            (encoded as u16).to_le_bytes(),
                        ]
                        .concat(),
                    );
                    context.cpsr |= Cpu::CPSR_THUMB;
                }
                context.extregs[..4]
                    .copy_from_slice(&[0x9abcdef0, 0x12345678, 0x76543210, 0xfedcba98]);
                let rn = ((instruction & 15) | ((instruction >> 1) & 16)) as usize;
                context.extregs[2 * rn..2 * rn + 4]
                    .copy_from_slice(&[0xfedcba98, 0x80ff7f01, 0xffffffff, 0x80000000]);
                cpu.swap_context(&mut context);
                assert!(
                    matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal),
                    "{instruction:08x}"
                );
                cpu.swap_context(&mut context);
                for (index, value) in expected.into_iter().enumerate() {
                    let actual = u64::from(context.extregs[2 * index])
                        | (u64::from(context.extregs[2 * index + 1]) << 32);
                    assert_eq!(actual, value, "{instruction:08x}, thumb={thumb}, d{index}");
                }
                assert_eq!(context.fpscr, 0x08000000);
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
            }
        }
    }

    #[test]
    fn neon_lane_transfers_preserve_unselected_bits_and_write_back() {
        let cases = [
            (0xf4a000ed, 1, 0xaa22334455667788_u64),
            (0xf4a004cd, 2, 0xbbaa334455667788),
            (0xf4a0088d, 4, 0xddccbbaa55667788),
        ];
        for (insn, bytes, expected) in cases {
            let (mut mem, mut cpu) = arm(&[insn, 0xf4810882]);
            mem.load(0x3000, &[0xaa, 0xbb, 0xcc, 0xdd]);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            context.regs[0] = 0x3000;
            context.regs[1] = 0x4000;
            context.regs[2] = 8;
            context.extregs[0] = 0x55667788;
            context.extregs[1] = 0x11223344;
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            assert_eq!(cpu.regs()[0], 0x3000 + bytes);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            assert_eq!(cpu.regs()[1], 0x4008);
            assert_eq!(
                &mem.bytes[0x4000..0x4004],
                &(expected >> 32).to_le_bytes()[..4]
            );
            cpu.swap_context(&mut context);
            assert_eq!(
                u64::from(context.extregs[0]) | u64::from(context.extregs[1]) << 32,
                expected
            );
        }
    }

    #[test]
    fn neon_signed_widening_keeps_negative_bytes() {
        let (mut mem, mut cpu) = arm(&[0xf2880a10]);
        let mut context = CpuContext::new();
        context.regs[15] = 0x1000;
        context.extregs[0] = 0x007fff80;
        cpu.swap_context(&mut context);
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
        cpu.swap_context(&mut context);
        assert_eq!(&context.extregs[..4], &[0xffffff80, 0x0000007f, 0, 0]);
    }

    #[test]
    fn neon_modified_immediate_preserves_logical_operation_semantics() {
        let cases = [
            (0, 0, 0x000000aa),
            (0, 1, 0xffffff55),
            (1, 0, 0x123456fa),
            (1, 1, 0x12345650),
            (8, 0, 0x00aa00aa),
            (10, 0, 0xaa00aa00),
            (12, 0, 0x0000aaff),
            (13, 0, 0x00aaffff),
            (12, 1, 0xffff5500),
            (14, 1, 0xff00ff00),
            (15, 0, 0xc1500000),
        ];
        for (cmode, op, expected) in cases {
            let (mut mem, mut cpu) = arm(&[0xf382001a | cmode << 8 | op << 5]);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            context.extregs[..2].fill(0x12345678);
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            cpu.swap_context(&mut context);
            assert_eq!(
                &context.extregs[..2],
                &[expected, expected],
                "cmode={cmode} op={op}"
            );
        }
    }

    #[test]
    fn neon_integer_masks_and_wrapping_arithmetic_do_not_change_flags() {
        for (insn, expected) in [
            (0xf2010802_u32, 0x01000080),
            (0xf3010802, 0xfffe007e),
            (0xf3010812, 0x0000ff00),
        ] {
            let (mut mem, mut cpu) = arm(&[insn]);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            context.cpsr = 0xa80f0010;
            context.extregs[2..6]
                .copy_from_slice(&[0x00ff807f, 0x00ff807f, 0x01018001, 0x01018001]);
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            cpu.swap_context(&mut context);
            assert_eq!(&context.extregs[..2], &[expected, expected]);
            assert_eq!(context.cpsr, 0xa80f0010);
        }
        // Actual initialization patterns: VTST.32 q8,q5,q8 and VCEQ.I16 d23,d23,#0.
        let (mut mem, mut cpu) = arm(&[0xf26a0870, 0xf3f57127]);
        let mut context = CpuContext::new();
        context.regs[15] = 0x1000;
        context.extregs[20..24].copy_from_slice(&[0, 0x80, 0x8000, 0x123480]);
        context.extregs[32..36].fill(0x80);
        context.extregs[46..48].copy_from_slice(&[0xffff0000, 0x80000000]);
        cpu.swap_context(&mut context);
        let mut budget = 2;
        assert!(matches!(
            cpu.run_or_step(&mut mem, Some(&mut budget)),
            CpuState::Normal
        ));
        cpu.swap_context(&mut context);
        assert_eq!(&context.extregs[32..36], &[0, u32::MAX, 0, u32::MAX]);
        assert_eq!(&context.extregs[46..48], &[0x0000ffff, 0x0000ffff]);
    }

    #[test]
    fn neon_scalar_float_matrix_and_aliased_scalar() {
        let instructions = [
            0xf3e0a9c0_u32,
            0xf3e689c1,
            0xf3e4c9c2,
            0xf24a8de8,
            0xf3e2a9c3,
            0xf2488dec,
            0xf2488dea,
        ];
        for thumb in [false, true] {
            let (mut mem, mut cpu) = arm(&instructions);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            if thumb {
                context.cpsr = Cpu::CPSR_USER_MODE | Cpu::CPSR_THUMB;
                for (index, word) in instructions.into_iter().enumerate() {
                    let word = 0xef000000 | ((word & 0x01000000) << 4) | (word & 0x00ffffff);
                    mem.load(
                        0x1000 + index * 4,
                        &[
                            (word >> 16) as u8,
                            (word >> 24) as u8,
                            word as u8,
                            (word >> 8) as u8,
                        ],
                    );
                }
            }
            for (index, value) in [(0, 2.0_f32), (2, 3.0), (4, 5.0), (6, 7.0)] {
                context.extregs[index] = value.to_bits();
            }
            for (start, scale) in [(32, 1.0_f32), (44, 10.0), (40, 100.0), (36, 1000.0)] {
                for lane in 0..4 {
                    context.extregs[start + lane] = ((lane + 1) as f32 * scale).to_bits();
                }
            }
            cpu.swap_context(&mut context);
            let mut budget = instructions.len() as u64;
            assert!(matches!(
                cpu.run_or_step(&mut mem, Some(&mut budget)),
                CpuState::Normal
            ));
            cpu.swap_context(&mut context);
            assert_eq!(
                context.extregs[48..52]
                    .iter()
                    .map(|&v| f32::from_bits(v))
                    .collect::<Vec<_>>(),
                [7532.0, 15064.0, 22596.0, 30128.0]
            );
        }
        // D form uses U=0 although bit6 is set, and the scalar aliases output.
        for (insn, expected) in [
            (0xf2a10960_u32, [12.0_f32, 20.0]),
            (0xf2a10160, [14.0, 24.0]),
            (0xf2a10560, [-10.0, -16.0]),
        ] {
            let (mut mem, mut cpu) = arm(&[insn]);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            context.extregs[..4].copy_from_slice(&[
                2.0_f32.to_bits(),
                4.0_f32.to_bits(),
                3.0_f32.to_bits(),
                5.0_f32.to_bits(),
            ]);
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            cpu.swap_context(&mut context);
            assert_eq!(&context.extregs[..2], &expected.map(f32::to_bits));
        }
    }

    #[test]
    fn neon_integer_multiply_accumulate_wraps_each_lane() {
        for (insn, a, b, expected) in [
            (0xf2010912_u32, 0x807fff02, 0x02020180, 0x00feff00),
            (0xf2110912, 0x8000ffff, 0x0002ffff, 1),
            (0xf2210912, 0xffffffff, 2, 0xfffffffe),
            (0xf2010902, 0x807fff02, 0x02020180, 0x01ff0001),
            (0xf3010902, 0x807fff02, 0x02020180, 0x01030201),
        ] {
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[insn]);
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.cpsr = 0xa80f0010;
                if thumb {
                    let word = 0xef000000 | ((insn & 0x01000000) << 4) | (insn & 0x00ffffff);
                    mem.load(
                        0x1000,
                        &[
                            (word >> 16) as u8,
                            (word >> 24) as u8,
                            word as u8,
                            (word >> 8) as u8,
                        ],
                    );
                    context.cpsr |= Cpu::CPSR_THUMB;
                }
                context.extregs[..6].copy_from_slice(&[0x01010101, 0x01010101, a, a, b, b]);
                cpu.swap_context(&mut context);
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                cpu.swap_context(&mut context);
                assert_eq!(&context.extregs[..2], &[expected; 2]);
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
            }
        }
        let (mut mem, mut cpu) = arm(&[0xf26629f2]); // VMUL.I32 q9,q11,q9 (aliased input).
        let mut context = CpuContext::new();
        context.regs[15] = 0x1000;
        context.extregs[36..40].copy_from_slice(&[0x80, 0x10000, 2, 0xffffffff]);
        context.extregs[44..48].copy_from_slice(&[0xff, 0x10000, 0xffffffff, 2]);
        cpu.swap_context(&mut context);
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
        cpu.swap_context(&mut context);
        assert_eq!(
            &context.extregs[36..40],
            &[0x7f80, 0, 0xfffffffe, 0xfffffffe]
        );
    }

    #[test]
    fn neon_extract_and_scalar_duplication_preserve_aliases() {
        for thumb in [false, true] {
            // VEXT.64 q9,q8,q8,#1; VDUP.32 q9,d16[1].
            let instructions = [0xf2f028e0_u32, 0xf3fc2c60];
            let (mut mem, mut cpu) = arm(&instructions);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            if thumb {
                context.cpsr = Cpu::CPSR_USER_MODE | Cpu::CPSR_THUMB;
                for (index, word) in instructions.into_iter().enumerate() {
                    let word = 0xef000000 | ((word & 0x01000000) << 4) | (word & 0x00ffffff);
                    mem.load(
                        0x1000 + index * 4,
                        &[
                            (word >> 16) as u8,
                            (word >> 24) as u8,
                            word as u8,
                            (word >> 8) as u8,
                        ],
                    );
                }
            }
            context.extregs[32..36].copy_from_slice(&[1, 2, 3, 4]);
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            cpu.swap_context(&mut context);
            assert_eq!(&context.extregs[36..40], &[3, 4, 1, 2]);
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            cpu.swap_context(&mut context);
            assert_eq!(&context.extregs[36..40], &[2; 4]);
        }
        // D form straddling the two inputs, then an in-place byte broadcast.
        let (mut mem, mut cpu) = arm(&[0xf2b10302, 0xf3b50c00]);
        let mut context = CpuContext::new();
        context.regs[15] = 0x1000;
        context.extregs[2..6].copy_from_slice(&[0x03020100, 0x07060504, 0x0b0a0908, 0x0f0e0d0c]);
        cpu.swap_context(&mut context);
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
        cpu.swap_context(&mut context);
        assert_eq!(&context.extregs[..2], &[0x06050403, 0x0a090807]);
        cpu.swap_context(&mut context);
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
        cpu.swap_context(&mut context);
        assert_eq!(&context.extregs[..2], &[0x05050505; 2]);
    }

    #[test]
    fn neon_reverse_blocks_and_register_shifts() {
        for (instruction, expected) in [
            (0xf3b00000_u32, 0x0807060504030201_u64),
            (0xf3b00080, 0x0403020108070605),
            (0xf3b00100, 0x0201040306050807),
            (0xf3b80000, 0x0506070801020304),
        ] {
            let (mut mem, mut cpu) = arm(&[instruction]);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            context.extregs[..2].copy_from_slice(&[0x05060708, 0x01020304]);
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            cpu.swap_context(&mut context);
            assert_eq!(
                u64::from(context.extregs[0]) | u64::from(context.extregs[1]) << 32,
                expected
            );
        }
        for (instruction, values, shifts, expected) in [
            (
                0xf3320444_u32,
                [1, 0x8000000000000000_u64],
                [63, 0xff],
                [0x8000000000000000, 0x4000000000000000],
            ),
            (0xf3320444, [u64::MAX, u64::MAX], [64, 0xc0], [0, 0]),
            // The high bits of the count are ignored; -128 must not overflow.
            (
                0xf2320444,
                [0x8000000000000000, 1],
                [0x123480, 0x12347f],
                [u64::MAX, 0],
            ),
        ] {
            let (mut mem, mut cpu) = arm(&[instruction]);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            for (index, value) in shifts.into_iter().chain(values).enumerate() {
                context.extregs[4 + index * 2] = value as u32;
                context.extregs[5 + index * 2] = (value >> 32) as u32;
            }
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            cpu.swap_context(&mut context);
            for (index, expected) in expected.into_iter().enumerate() {
                assert_eq!(
                    u64::from(context.extregs[index * 2])
                        | u64::from(context.extregs[index * 2 + 1]) << 32,
                    expected
                );
            }
        }
    }

    #[test]
    fn neon_integer_abs_neg_wrap_at_signed_minimum() {
        for (instruction, input, expected) in [
            (0xf3b10380_u32, 0x807fff01_u32, 0x808101ff_u32),
            (0xf3b10300, 0x807fff01, 0x807f0101),
            (0xf3b50380, 0x8000ffff, 0x80000001),
            (0xf3b50300, 0x8000ffff, 0x80000001),
            (0xf3b90380, 0x80000000, 0x80000000),
            (0xf3b90300, 0xffffffff, 1),
            // Actual high-Q in-place encoding from the CRC table initializer.
            (0xf3f983e8, 1, 0xffffffff),
        ] {
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[instruction]);
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.cpsr = 0xa80f0010;
                if thumb {
                    let encoded =
                        0xef000000 | ((instruction & 0x01000000) << 4) | (instruction & 0x00ffffff);
                    mem.load(
                        0x1000,
                        &[
                            (encoded >> 16) as u8,
                            (encoded >> 24) as u8,
                            encoded as u8,
                            (encoded >> 8) as u8,
                        ],
                    );
                    context.cpsr |= Cpu::CPSR_THUMB;
                }
                let start = if instruction == 0xf3f983e8 { 48 } else { 0 };
                let count = if start == 48 { 4 } else { 2 };
                context.extregs[start..start + count].fill(input);
                context.extregs[60] = 0xdeadbeef;
                cpu.swap_context(&mut context);
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                cpu.swap_context(&mut context);
                assert!(context.extregs[start..start + count]
                    .iter()
                    .all(|&value| value == expected));
                assert_eq!(context.extregs[60], 0xdeadbeef);
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
            }
        }
    }

    #[test]
    fn neon_high_narrow_arithmetic_matches_independent_arm_execution() {
        // Expected D30 values were captured using Unicorn's ARM CPU model.
        // All variants alias Q15's low half and leave its upper half intact.
        for (instruction, expected) in [
            (0xf2cee4aa_u32, 0x7fff7f7f807f0001_u64),
            (0xf3cee4aa, 0x8000808080800001),
            (0xf2cee6aa, 0x7fff807f8080ffff),
            (0xf3cee6aa, 0x800080808080ff00),
            (0xf2dee4aa, 0x7fff7fff80020000),
            (0xf3dee4aa, 0x80007fff80020000),
            (0xf2dee6aa, 0x7fff80008000feff),
            (0xf3dee6aa, 0x800080008001ff00),
            (0xf2eee4aa, 0x8000000080028000),
            (0xf3eee4aa, 0x8000000080028000),
            (0xf2eee6aa, 0x7fffffff80008001),
            (0xf3eee6aa, 0x8000000080008002),
        ] {
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[instruction]);
                let mut context = CpuContext::new();
                context.regs[15] = 0x1000;
                context.cpsr = 0xa80f0010;
                context.fpscr = 0x08000000;
                if thumb {
                    let encoded =
                        0xef000000 | ((instruction & 0x01000000) << 4) | (instruction & 0x00ffffff);
                    mem.load(
                        0x1000,
                        &[
                            (encoded >> 16) as u8,
                            (encoded >> 24) as u8,
                            encoded as u8,
                            (encoded >> 8) as u8,
                        ],
                    );
                    context.cpsr |= Cpu::CPSR_THUMB;
                }
                context.extregs[60..64]
                    .copy_from_slice(&[0xff80007f, 0x80018000, 0xffffffff, 0xffffffff]);
                context.extregs[52..56]
                    .copy_from_slice(&[0x00800081, 0x0000ffff, 0x7fff8000, 0x80000000]);
                cpu.swap_context(&mut context);
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                cpu.swap_context(&mut context);
                assert_eq!(
                    u64::from(context.extregs[60]) | u64::from(context.extregs[61]) << 32,
                    expected,
                    "instruction {instruction:08x}, thumb={thumb}"
                );
                assert_eq!(&context.extregs[62..64], &[u32::MAX; 2]);
                assert_eq!(
                    &context.extregs[52..56],
                    &[0x00800081, 0x0000ffff, 0x7fff8000, 0x80000000]
                );
                assert_eq!(context.regs[15], 0x1004);
                assert_eq!(
                    context.cpsr,
                    0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                );
                assert_eq!(context.fpscr, 0x08000000);
            }
        }
    }

    fn compare_zero_case(instruction: u32, input: &[u32], expected: &[u32], fpscr_flags: u32) {
        for thumb in [false, true] {
            let (mut mem, mut cpu) = arm(&[instruction]);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            context.cpsr = 0xa80f0010;
            context.fpscr = 0x08000000;
            context.extregs[..input.len()].copy_from_slice(input);
            context.extregs[8] = 0xdeadbeef;
            if thumb {
                let encoded =
                    0xef000000 | ((instruction & 0x01000000) << 4) | (instruction & 0x00ffffff);
                mem.load(
                    0x1000,
                    &[
                        (encoded >> 16) as u8,
                        (encoded >> 24) as u8,
                        encoded as u8,
                        (encoded >> 8) as u8,
                    ],
                );
                context.cpsr |= Cpu::CPSR_THUMB;
            }
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            cpu.swap_context(&mut context);
            assert_eq!(
                &context.extregs[..expected.len()],
                expected,
                "{instruction:08x}"
            );
            assert_eq!(context.extregs[8], 0xdeadbeef);
            assert_eq!(context.fpscr, 0x08000000 | fpscr_flags, "{instruction:08x}");
            assert_eq!(context.regs[15], 0x1004);
            assert_eq!(
                context.cpsr,
                0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
            );
        }
    }

    #[test]
    fn neon_signed_zero_comparisons_cover_widths_predicates_and_aliases() {
        let all = u32::MAX;
        for (size, input, masks) in [
            (
                0_u32,
                [0x0100ff80; 4],
                [
                    [0xff000000; 4],
                    [0xffff0000; 4],
                    [0x00ff0000; 4],
                    [0x00ffffff; 4],
                    [0x0000ffff; 4],
                ],
            ),
            (
                1,
                [0xffff8000, 0x00010000, 0xffff8000, 0x00010000],
                [
                    [0, 0xffff0000, 0, 0xffff0000],
                    [0, all, 0, all],
                    [0, 0x0000ffff, 0, 0x0000ffff],
                    [all, 0x0000ffff, all, 0x0000ffff],
                    [all, 0, all, 0],
                ],
            ),
            (
                2,
                [0x80000000, all, 0, 1],
                [
                    [0, 0, 0, all],
                    [0, 0, all, all],
                    [0, 0, all, 0],
                    [all, all, all, 0],
                    [all, all, 0, 0],
                ],
            ),
        ] {
            for (operation, expected) in masks.iter().enumerate() {
                for quad in [false, true] {
                    let count = if quad { 4 } else { 2 };
                    let instruction = 0xf3b10000
                        | (size << 18)
                        | ((operation as u32) << 7)
                        | ((quad as u32) << 6);
                    compare_zero_case(instruction, &input[..count], &expected[..count], 0);
                }
            }
        }
        // The observed high-register VCLT.S32 q9,q12,#0 encoding.
        let (mut mem, mut cpu) = arm(&[0xf3f92268]);
        let mut context = CpuContext::new();
        context.regs[15] = 0x1000;
        context.extregs[48..52].copy_from_slice(&[0x80000000, u32::MAX, 0, 1]);
        cpu.swap_context(&mut context);
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
        cpu.swap_context(&mut context);
        assert_eq!(&context.extregs[36..40], &[u32::MAX, u32::MAX, 0, 0]);
    }

    #[test]
    fn neon_float_zero_comparisons_match_arm_nan_denormal_and_signed_zero_rules() {
        // Special-value results and FPSCR flags checked against Unicorn ARM.
        let all = u32::MAX;
        for operation in 0..5 {
            let instruction = 0xf3b90400 | (operation << 7);
            let masks = [[all, 0], [all, 0], [0, 0], [0, all], [0, all]];
            compare_zero_case(
                instruction,
                &[1.0f32.to_bits(), (-1.0f32).to_bits()],
                &masks[operation as usize],
                0,
            );
            let zero_masks = if matches!(operation, 1..=3) {
                [all; 2]
            } else {
                [0; 2]
            };
            compare_zero_case(instruction, &[0, 0x80000000], &zero_masks, 0);
            compare_zero_case(instruction, &[1, 0x80000001], &zero_masks, 0x80);
            compare_zero_case(
                instruction,
                &[0x7fc00000; 2],
                &[0; 2],
                if operation == 2 { 0 } else { 1 },
            );
            compare_zero_case(instruction, &[0x7f800001; 2], &[0; 2], 1);
        }
    }

    #[test]
    fn arm_multiply_subtract_wraps_and_preserves_flags_and_aliased_inputs() {
        for rd in [0, 1, 2, 6] {
            for (multiplicand, multiplier, accumulator, expected) in [
                (2_u32, 3_u32, 20_u32, 14_u32),
                (u32::MAX, 2, 1, 3),
                (0x10000, 0x10000, 0xabcdef01, 0xabcdef01),
            ] {
                // MLS Rd,R2,R0,R1, including all three source aliases.
                let (mut mem, mut cpu) = arm(&[0xe0601092 | (rd << 16)]);
                let mut context = CpuContext::new();
                context.regs[0] = multiplier;
                context.regs[1] = accumulator;
                context.regs[2] = multiplicand;
                context.regs[15] = 0x1000;
                context.cpsr = 0xa80f0010;
                cpu.swap_context(&mut context);
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                cpu.swap_context(&mut context);
                assert_eq!(context.regs[rd as usize], expected);
                assert_eq!(context.cpsr, 0xa80f0010);
                assert_eq!(context.regs[15], 0x1004);
            }
        }
    }

    #[test]
    fn legacy_cp15_barriers_preserve_registers_and_reject_other_operations() {
        for instruction in [0xee074fba_u32, 0xee07af9a, 0xee072f95] {
            let (mut mem, mut cpu) = arm(&[instruction]);
            let mut context = CpuContext::new();
            for i in 0..15 {
                context.regs[i] = 0xabc00000 + i as u32;
            }
            context.regs[15] = 0x1000;
            context.cpsr = 0xa80f0010;
            let expected = context.regs[..15].to_vec();
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            cpu.swap_context(&mut context);
            assert_eq!(&context.regs[..15], expected.as_slice());
            assert_eq!(context.regs[15], 0x1004);
            assert_eq!(context.cpsr, 0xa80f0010);
        }
        // A CP15 read and a cache-maintenance operation are not barriers.
        for instruction in [0xee174fba, 0xee074f15] {
            let (mut mem, mut cpu) = arm(&[instruction]);
            assert!(matches!(
                cpu.run_or_step(&mut mem, None),
                CpuState::Error(CpuError::UndefinedInstruction)
            ));
        }
    }

    #[test]
    fn packed_halfwords_cover_arm_thumb_shifts_and_source_aliases() {
        for (top_bottom, shift, expected) in [
            (false, 0, 0x89ab5678_u32),
            (false, 16, 0xcdef5678),
            (false, 31, 0x80005678),
            (true, 0, 0x1234ffff),
            (true, 1, 0x1234e6f7),
            (true, 16, 0x123489ab),
            (true, 31, 0x1234ffff),
        ] {
            for thumb in [false, true] {
                for rd in 0..3 {
                    let instruction = if thumb {
                        0xeac00001
                            | ((shift >> 2) << 12)
                            | ((shift & 3) << 6)
                            | ((top_bottom as u32) << 5)
                            | (rd << 8)
                    } else {
                        0xe6800011 | (shift << 7) | ((top_bottom as u32) << 6) | (rd << 12)
                    };
                    let (mut mem, mut cpu) = arm(&[instruction]);
                    let mut context = CpuContext::new();
                    context.regs[..3].copy_from_slice(&[0x12345678, 0x89abcdef, 0xdeadbeef]);
                    context.regs[15] = 0x1000;
                    context.cpsr = 0xa80f0010;
                    if thumb {
                        mem.load(
                            0x1000,
                            &[
                                (instruction >> 16) as u8,
                                (instruction >> 24) as u8,
                                instruction as u8,
                                (instruction >> 8) as u8,
                            ],
                        );
                        context.cpsr |= Cpu::CPSR_THUMB;
                    }
                    cpu.swap_context(&mut context);
                    assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                    cpu.swap_context(&mut context);
                    assert_eq!(context.regs[rd as usize], expected);
                    assert_eq!(context.regs[15], 0x1004);
                    assert_eq!(
                        context.cpsr,
                        0xa80f0010 | if thumb { Cpu::CPSR_THUMB } else { 0 }
                    );
                }
            }
        }
    }

    #[test]
    fn vector_conversion_is_not_intercepted_by_high_narrow_decoder() {
        for thumb in [false, true] {
            // VCVT.F32.S32 d8,d16, with the same low opcode as VSUBHN.
            let instruction = if thumb { 0xffbb8620_u32 } else { 0xf3bb8620 };
            let (mut mem, mut cpu) = arm(&[instruction]);
            let mut context = CpuContext::new();
            context.regs[15] = 0x1000;
            context.extregs[32..34].copy_from_slice(&[42, (-17i32) as u32]);
            if thumb {
                mem.load(
                    0x1000,
                    &[
                        (instruction >> 16) as u8,
                        (instruction >> 24) as u8,
                        instruction as u8,
                        (instruction >> 8) as u8,
                    ],
                );
                context.cpsr |= Cpu::CPSR_THUMB;
            }
            cpu.swap_context(&mut context);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            cpu.swap_context(&mut context);
            assert_eq!(
                &context.extregs[16..18],
                &[42.0f32.to_bits(), (-17.0f32).to_bits()]
            );
        }
    }

    #[test]
    fn vfp_execution_and_thread_context_roundtrip() {
        let (mut mem, mut cpu) = arm(&[0xee300a20, 0xef000006]); // VADD.F32 s0,s0,s1
        let mut context = CpuContext::new();
        context.regs[15] = 0x1000;
        context.cpsr = Cpu::CPSR_USER_MODE;
        context.extregs[0] = 1.5_f32.to_bits();
        context.extregs[1] = 2.25_f32.to_bits();
        context.fpscr = 0x01000000;
        cpu.swap_context(&mut context);
        let mut budget = 10;
        assert!(matches!(
            cpu.run_or_step(&mut mem, Some(&mut budget)),
            CpuState::Svc(6)
        ));
        cpu.swap_context(&mut context);
        assert_eq!(f32::from_bits(context.extregs[0]), 3.75);
        assert_eq!(context.fpscr & 0x01000000, 0x01000000);
        assert_eq!(context.regs[15], 0x1008);
        assert_eq!(cpu.regs()[15], 0x1000);
    }

    #[test]
    fn linker_stub_rewrite_is_observed_without_translation() {
        let (mut mem, mut cpu) = arm(&[0xef000001]);
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Svc(1)));
        mem.load(0x1000, &0xef000002_u32.to_le_bytes());
        cpu.invalidate_cache_range(0x1000, 4);
        cpu.regs_mut()[15] = 0x1000;
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Svc(2)));
    }

    #[test]
    fn unknown_thumb_system_instruction_is_not_silently_ignored() {
        let (mut mem, mut cpu) = arm(&[]);
        // MRS r0,APSR (not implemented), followed by a trap that must not run.
        mem.load(0x2000, &[0xef, 0xf3, 0x00, 0x80, 0x01, 0xdf]);
        cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x2001));
        assert!(matches!(
            cpu.run_or_step(&mut mem, None),
            CpuState::Error(CpuError::UndefinedInstruction)
        ));
    }

    #[test]
    fn exclusive_reservation_does_not_leak_between_guest_threads() {
        // LDREX r0,[r1]; STREX r2,r0,[r1].
        let (mut mem, mut cpu) = arm(&[0xe1910f9f, 0xe1812f90]);
        cpu.regs_mut()[1] = 0x3000;
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
        let mut other = CpuContext::new();
        other.regs[15] = 0x1004;
        other.regs[1] = 0x3000;
        other.regs[0] = 42;
        cpu.swap_context(&mut other);
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
        assert_eq!(cpu.regs()[2], 1, "STREX must fail after switching threads");
    }

    #[test]
    fn arm_and_thumb_thread_storage_registers_and_context_isolation() {
        for thumb in [false, true] {
            for rt in 0..15usize {
                let write = 0xee0d_0f50 | ((rt as u32) << 12);
                let read = 0xee1d_0f50 | ((rt as u32) << 12);
                let readonly = 0xee1d_0f70 | ((rt as u32) << 12);
                let (mut mem, mut cpu) = arm(&[write, read, readonly]);
                if thumb {
                    let bytes: Vec<_> = [write, read, readonly].iter().flat_map(|v| {
                        ((v >> 16) as u16).to_le_bytes().into_iter()
                            .chain((*v as u16).to_le_bytes())
                    }).collect();
                    mem.load(0x1000, &bytes);
                    cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1001));
                }
                cpu.set_thread_pointer(0x4567_8000);
                cpu.regs_mut()[rt] = 0x1234_abcd;
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                cpu.regs_mut()[rt] = 0;
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                assert_eq!(cpu.regs()[rt], 0x1234_abcd);
                let mut other = CpuContext::new();
                other.regs[15] = 0x1008;
                other.cpsr = 0x10 | if thumb { 0x20 } else { 0 };
                other.tpidruro = 0x9876_5000;
                cpu.swap_context(&mut other);
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                assert_eq!(cpu.regs()[rt], 0x9876_5000);
                cpu.swap_context(&mut other);
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
                assert_eq!(cpu.regs()[rt], 0x4567_8000);
                assert_eq!(other.tpidrurw, 0);
                assert_eq!(cpu.cpsr() & 0xf000_0000, 0);
            }
        }
    }

    #[test]
    fn preload_hints_never_load_pc_fault_or_modify_registers() {
        fn check(insn: u32, thumb: bool) {
            let (mut mem, mut cpu) = arm(&[insn]);
            if thumb {
                mem.load(0x1000, &[(insn >> 16) as u16, insn as u16]
                    .into_iter().flat_map(u16::to_le_bytes).collect::<Vec<_>>());
                cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1001));
            }
            // All address registers point outside mapped memory. Hints must
            // still complete and preserve general registers, flags and mode.
            for register in 0..15 { cpu.regs_mut()[register] = 0x8000_0000 + register as u32; }
            cpu.set_cpsr(cpu.cpsr() | 0xf800_0000);
            let before = *cpu.regs(); let status = cpu.cpsr();
            let bytes = mem.bytes.clone();
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal), "{insn:08x} thumb={thumb}");
            assert_eq!(&cpu.regs()[..15], &before[..15], "{insn:08x}");
            assert_eq!(cpu.regs()[15], 0x1004, "{insn:08x}");
            assert_eq!(cpu.cpsr(), status, "{insn:08x}");
            assert_eq!(mem.bytes, bytes, "{insn:08x}");
        }
        for base in [0xf810_f000u32, 0xf830_f000, 0xf910_f000] { // PLD, PLDW, PLI
            for rn in 0..15 {
                for offset in [0, 1, 255, 4095] {
                    check(base | 0x0080_0000 | (rn << 16) | offset, true);
                }
                for offset in [0, 1, 255] { check(base | (rn << 16) | 0xc00 | offset, true); }
                for rm in 0..15 {
                    for shift in 0..4 { check(base | (rn << 16) | (shift << 4) | rm, true); }
                }
            }
        }
        for base in [0xf81f_f000u32, 0xf91f_f000] { // PLD/PLI literal, both signs
            for add in [0, 0x0080_0000] {
                for offset in [0, 1, 255, 4095] { check(base | add | offset, true); }
            }
        }
        for base in [0xf510_f000u32, 0xf550_f000, 0xf450_f000] {
            let write = base == 0xf510_f000;
            for rn in 0..if write {15} else {16} {
                for add in [0, 0x0080_0000] {
                    for offset in [0, 1, 255, 4095] { check(base | (rn << 16) | add | offset, false); }
                    for rm in 0..15 {
                        for kind in 0..4 {
                            for shift in [0, 1, 31] {
                                check(base | 0x0200_0000 | (rn << 16) | add | (shift << 7) | (kind << 5) | rm, false);
                            }
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn preload_aliases_preserve_real_byte_halfword_and_pc_loads() {
        for (insn, expected) in [(0xf894_0000u32, 0x34), (0xf8b4_0000, 0x1234), (0xf994_0000, 0x34)] {
            let (mut mem, mut cpu) = arm(&[]);
            mem.load(0x1000, &[(insn >> 16) as u16, insn as u16]
                .into_iter().flat_map(u16::to_le_bytes).collect::<Vec<_>>());
            cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1001));
            cpu.regs_mut()[4] = 0x3000;
            mem.load(0x3000, &[0x34, 0x12, 0, 0]);
            assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
            assert_eq!(cpu.regs()[0], expected);
        }
        // Word load into PC is a real indirect branch and must remain one.
        let (mut mem, mut cpu) = arm(&[]);
        mem.load(0x1000, &[0xd4, 0xf8, 0x00, 0xf0]); // LDR.W PC,[R4]
        mem.load(0x3000, &0x4001u32.to_le_bytes());
        cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1001)); cpu.regs_mut()[4] = 0x3000;
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
        assert_eq!(cpu.regs()[15], 0x4000);
        assert_ne!(cpu.cpsr() & 0x20, 0);
    }

    #[test]
    fn user_thread_pointer_rejects_privileged_registers_and_readonly_writes() {
        for insn in [0xee0d_0f70u32, 0xee1d_0f90, 0xee0d_0f90] {
            for thumb in [false, true] {
                let (mut mem, mut cpu) = arm(&[insn]);
                if thumb {
                    mem.load(0x1000, &[(insn >> 16) as u16, insn as u16]
                        .into_iter().flat_map(u16::to_le_bytes).collect::<Vec<_>>());
                    cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1001));
                }
                assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Error(CpuError::UndefinedInstruction)));
            }
        }
        // MRCEQ must leave the destination unchanged when Z=0.
        let (mut mem, mut cpu) = arm(&[0x0e1d_1f70]);
        cpu.set_thread_pointer(0x3000);
        cpu.regs_mut()[1] = 7;
        assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Normal));
        assert_eq!(cpu.regs()[1], 7);
    }
}
