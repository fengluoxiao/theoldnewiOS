use oldnewios_cpu_tests::{
    abi::GuestFunction,
    cpu::{Cpu, CpuContext, CpuError, CpuState},
    mem::Mem,
};
const RET: u32 = 0x800000;
#[test]
fn interpreted_arm_loop_uses_real_stubs_and_computes_an_independent_checksum() {
    let (mut cpu, mut mem) = fixture();
    let words = [
        0xe92d41f0u32,
        0xe1a04000,
        0xe1a05001,
        0xe1a06002,
        0xe1a07003,
        0xe3a08000,
        0xe1a00004,
        0xe1a01005,
        0xe12fff37,
        0xe1a00004,
        0xe12fff36,
        0xe0888000,
        0xe2555001,
        0x1afffff7,
        0xe1a00008,
        0xe8bd81f0,
    ];
    for (index, word) in words.iter().enumerate() {
        mem.load(0x1100 + index * 4, &word.to_le_bytes());
    }
    mem.load(0x2000, &0xef00007fu32.to_le_bytes());
    cpu.regs_mut()[0] = 3;
    cpu.regs_mut()[1] = 100;
    cpu.regs_mut()[2] = 0x1000;
    cpu.regs_mut()[3] = 0x1020;
    cpu.regs_mut()[13] = 0xf000;
    cpu.regs_mut()[14] = 0x2000;
    cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1100));
    let mut ticks = 10000;
    assert!(matches!(
        cpu.run_or_step(&mut mem, Some(&mut ticks)),
        CpuState::Svc(127)
    ));
    assert_eq!(cpu.regs()[0], 5050);
    assert_eq!(cpu.fast_tsd_calls(), 200);
    assert_eq!(cpu.regs()[13], 0xf000);
}
fn fixture() -> (Cpu, Mem) {
    let mut mem = Mem::new();
    mem.load(0x1000, &[0x03, 0x00, 0x00, 0xef, 0x1e, 0xff, 0x2f, 0xe1]);
    mem.load(0x1020, &[0x04, 0x00, 0x00, 0xef, 0x1e, 0xff, 0x2f, 0xe1]);
    let mut cpu = Cpu::new(Some(&mut mem));
    cpu.sync_fast_tsd_symbols(
        ["_pthread_getspecific", "_pthread_setspecific"].into_iter(),
        3,
        RET,
    );
    cpu.set_thread_pointer(0x3000);
    (cpu, mem)
}
fn call(cpu: &mut Cpu, mem: &mut Mem, set: bool, key: u32, value: u32) -> CpuState {
    cpu.branch(GuestFunction::from_addr_with_thumb_bit(if set {
        0x1020
    } else {
        0x1000
    }));
    cpu.regs_mut()[0] = key;
    cpu.regs_mut()[1] = value;
    cpu.run_or_step(mem, None)
}
#[test]
fn valid_reserved_and_dynamic_keys_match_inline_storage_and_deletion() {
    let (mut cpu, mut mem) = fixture();
    for key in [0, 1, 3, 255, 256, 511, 767] {
        if key >= 256 {
            cpu.set_tsd_key_valid(key, true);
        }
        assert!(matches!(
            call(&mut cpu, &mut mem, true, key, 0x12345678),
            CpuState::Normal
        ));
        assert_eq!(cpu.regs()[0], 0);
        let address = 0x3000 + key as usize * 4;
        assert_eq!(
            &mem.bytes[address..address + 4],
            &0x12345678u32.to_le_bytes()
        );
        mem.load(address, &0xfedcba98u32.to_le_bytes());
        assert!(matches!(
            call(&mut cpu, &mut mem, false, key, 0),
            CpuState::Normal
        ));
        assert_eq!(cpu.regs()[0], 0xfedcba98);
        if key >= 256 {
            cpu.set_tsd_key_valid(key, false);
        }
    }
    for key in [256, 511, 767, 768, u32::MAX] {
        assert!(matches!(
            call(&mut cpu, &mut mem, false, key, 0),
            CpuState::Normal
        ));
        assert_eq!(cpu.regs()[0], 0);
        assert!(matches!(
            call(&mut cpu, &mut mem, true, key, 7),
            CpuState::Normal
        ));
        assert_eq!(cpu.regs()[0], 22);
    }
}
#[test]
fn contexts_preserve_separate_tables_without_caching_slot_values() {
    let (mut cpu, mut mem) = fixture();
    cpu.set_tsd_key_valid(300, true);
    assert!(matches!(
        call(&mut cpu, &mut mem, true, 300, 123),
        CpuState::Normal
    ));
    let mut worker = CpuContext::default();
    worker.tpidruro = 0x5000;
    cpu.swap_context(&mut worker);
    assert!(matches!(
        call(&mut cpu, &mut mem, false, 300, 0),
        CpuState::Normal
    ));
    assert_eq!(cpu.regs()[0], 0);
    assert!(matches!(
        call(&mut cpu, &mut mem, true, 300, 456),
        CpuState::Normal
    ));
    cpu.swap_context(&mut worker);
    assert!(matches!(
        call(&mut cpu, &mut mem, false, 300, 0),
        CpuState::Normal
    ));
    assert_eq!(cpu.regs()[0], 123);
    cpu.swap_context(&mut worker);
    assert!(matches!(
        call(&mut cpu, &mut mem, false, 300, 0),
        CpuState::Normal
    ));
    assert_eq!(cpu.regs()[0], 456);
}
#[test]
fn normal_and_lazy_stubs_return_correctly_preserving_flags_and_registers() {
    let (mut cpu, mut mem) = fixture();
    cpu.set_cpsr(0xa80f0010);
    cpu.regs_mut()[4] = 0x11223344;
    cpu.regs_mut()[14] = 0x2001;
    assert!(matches!(
        call(&mut cpu, &mut mem, true, 3, 123),
        CpuState::Normal
    ));
    assert_eq!(cpu.regs()[15], 0x1024);
    assert_eq!(cpu.cpsr(), 0xa80f0010);
    let mut ticks = 1;
    assert!(matches!(
        cpu.run_or_step(&mut mem, Some(&mut ticks)),
        CpuState::Normal
    ));
    assert_eq!(cpu.regs()[15], 0x2000);
    assert_ne!(cpu.cpsr() & 0x20, 0);
    assert_eq!(cpu.regs()[4], 0x11223344);
    mem.load(0x1000, &(0xef000003u32 | RET).to_le_bytes());
    assert!(matches!(
        call(&mut cpu, &mut mem, false, 3, 0),
        CpuState::Normal
    ));
    assert_eq!(cpu.regs()[0], 123);
    assert_eq!(cpu.regs()[15], 0x2000);
    assert_ne!(cpu.cpsr() & 0x20, 0);
    cpu.regs_mut()[14] = 0x2010;
    assert!(matches!(
        call(&mut cpu, &mut mem, false, 3, 0),
        CpuState::Normal
    ));
    assert_eq!(cpu.regs()[15], 0x2010);
    assert_eq!(cpu.cpsr() & 0x20, 0);
}
#[test]
fn binding_identity_fallback_memory_faults_and_budget_are_preserved() {
    let (mut cpu, mut mem) = fixture();
    cpu.set_thread_pointer(0);
    assert!(matches!(
        call(&mut cpu, &mut mem, false, 3, 0),
        CpuState::Svc(3)
    ));
    cpu.set_thread_pointer(0xfffffffc);
    assert!(matches!(
        call(&mut cpu, &mut mem, false, 3, 0),
        CpuState::Error(CpuError::MemoryError)
    ));
    cpu.set_thread_pointer(0x3000);
    cpu.set_fast_tsd_enabled(false);
    assert!(matches!(
        call(&mut cpu, &mut mem, false, 3, 0),
        CpuState::Svc(3)
    ));
    cpu.set_fast_tsd_enabled(true);
    cpu.sync_fast_tsd_symbols(
        [
            "_pthread_getspecific",
            "_pthread_setspecific",
            "_another_api",
        ]
        .into_iter(),
        3,
        RET,
    );
    mem.load(0x1040, &0xef000005u32.to_le_bytes());
    cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1040));
    assert!(matches!(cpu.run_or_step(&mut mem, None), CpuState::Svc(5)));
    // A leaf call and its following BX LR each consume one original instruction.
    cpu.branch(GuestFunction::from_addr_with_thumb_bit(0x1000));
    cpu.regs_mut()[0] = 3;
    cpu.regs_mut()[14] = 0x2000;
    let mut ticks = 1;
    assert!(matches!(
        cpu.run_or_step(&mut mem, Some(&mut ticks)),
        CpuState::Normal
    ));
    assert_eq!(ticks, 0);
    assert_eq!(cpu.regs()[15], 0x1004);
    let before = cpu.fast_tsd_calls();
    let mut ticks = 0;
    assert!(matches!(
        cpu.run_or_step(&mut mem, Some(&mut ticks)),
        CpuState::Normal
    ));
    assert_eq!(before, cpu.fast_tsd_calls());
}
