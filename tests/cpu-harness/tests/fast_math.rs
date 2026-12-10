use oldnewios_cpu_tests::{
    abi::GuestFunction,
    cpu::{Cpu, CpuState},
    mem::Mem,
};
const RET: u32 = 0x800000;
const SYMBOLS: [&str; 8] = [
    "_floorf", "_ceilf", "_truncf", "_roundf", "_floor", "_ceil", "_trunc", "_round",
];

#[test]
fn registered_math_calls_obey_soft_float_results_and_both_return_encodings() {
    let mut memory = Mem::new();
    let mut cpu = Cpu::new(Some(&mut memory));
    cpu.sync_fast_tsd_symbols(SYMBOLS.into_iter(), 3, RET);
    // Expected values are literal rounding results, not the implementation.
    for (index, expected) in [-2.0f64, -1.0, -1.0, -2.0, -2.0, -1.0, -1.0, -2.0]
        .into_iter()
        .enumerate()
    {
        for lazy in [false, true] {
            let svc = index as u32 + 3 | if lazy { RET } else { 0 };
            memory.load(0x1000, &(0xef000000u32 | svc).to_le_bytes());
            cpu.set_cpsr(0xa0000010);
            cpu.regs_mut().fill(0xabcdef01);
            cpu.regs_mut()[0] = if index < 4 {
                (-1.5f32).to_bits()
            } else {
                (-1.5f64).to_bits() as u32
            };
            if index >= 4 {
                cpu.regs_mut()[1] = ((-1.5f64).to_bits() >> 32) as u32;
            }
            cpu.regs_mut()[14] = 0x2001;
            cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1000));
            assert!(matches!(
                cpu.run_or_step(&mut memory, None),
                CpuState::Normal
            ));
            if index < 4 {
                assert_eq!(cpu.regs()[0], (expected as f32).to_bits());
                assert_eq!(cpu.regs()[1], 0xabcdef01);
            } else {
                assert_eq!(
                    u64::from(cpu.regs()[0]) | (u64::from(cpu.regs()[1]) << 32),
                    expected.to_bits()
                );
            }
            assert!(cpu.regs()[2..14].iter().all(|&value| value == 0xabcdef01));
            assert_eq!(cpu.regs()[14], 0x2001);
            assert_eq!(cpu.regs()[15], if lazy { 0x2000 } else { 0x1004 });
            assert_eq!(cpu.cpsr(), if lazy { 0xa0000030 } else { 0xa0000010 });
        }
    }
    assert_eq!(cpu.fast_math_calls(), 16);
    assert_eq!(cpu.fast_tsd_calls(), 0);
}

#[test]
fn disabled_or_unregistered_imports_keep_the_normal_svc_boundary() {
    let mut memory = Mem::new();
    let mut cpu = Cpu::new(Some(&mut memory));
    cpu.sync_fast_tsd_symbols(["_floorf", "_sqrtf"].into_iter(), 3, RET);
    for (svc, enabled) in [(3u32, false), (4u32, true)] {
        memory.load(0x1000, &(0xef000000u32 | svc).to_le_bytes());
        cpu.regs_mut()[0] = 0x7fc00000;
        cpu.set_fast_tsd_enabled(enabled);
        cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1000));
        assert!(matches!(cpu.run_or_step(&mut memory, None), CpuState::Svc(value) if value == svc));
        assert_eq!(cpu.regs()[0], 0x7fc00000);
    }
    assert_eq!(cpu.fast_math_calls(), 0);
}

#[test]
fn thumb_service_keeps_flags_and_next_instruction_for_ordinary_stubs() {
    let mut memory = Mem::new();
    let mut cpu = Cpu::new(Some(&mut memory));
    cpu.sync_fast_tsd_symbols(["_floorf"].into_iter(), 3, RET);
    memory.load(0x1000, &0xdf03u16.to_le_bytes());
    cpu.regs_mut()[0] = 1.5f32.to_bits();
    cpu.set_cpsr(0xf0000030);
    cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1001));
    assert!(matches!(cpu.run_or_step(&mut memory, None), CpuState::Normal));
    assert_eq!(cpu.regs()[0], 1.0f32.to_bits());
    assert_eq!(cpu.regs()[15], 0x1002);
    assert_eq!(cpu.cpsr(), 0xf0000030);
}
