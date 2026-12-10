use oldnewios_cpu_tests::{
    cpu::{Cpu, CpuContext, CpuState},
    mem::Mem,
};
#[path = "../../../scripts/native-probes/signed_half_vectors.rs"]
mod vectors;
#[test]
fn halfword_multiply_families_preserve_aliases_and_sticky_q() {
    let mut memory = Mem::new();
    let mut cpu = Cpu::new(Some(&mut memory));
    let count = vectors::verify(|word, thumb, regs, cpsr| {
        memory.load(
            0x1000,
            &if thumb { word.rotate_left(16) } else { word }.to_le_bytes(),
        );
        let mut context = CpuContext::new();
        context.regs = regs;
        context.cpsr = cpsr;
        cpu.swap_context(&mut context);
        let state = cpu.run_or_step(&mut memory, None);
        cpu.swap_context(&mut context);
        (
            matches!(state, CpuState::Normal),
            context.regs,
            context.cpsr,
        )
    });
    assert!(count > 10000);
}
