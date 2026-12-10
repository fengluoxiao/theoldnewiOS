use oldnewios_cpu_tests::{
    cpu::{Cpu, CpuContext, CpuState},
    mem::Mem,
};
#[path = "../../../scripts/native-probes/neon_fixed_vectors.rs"]
mod vectors;
#[test]
fn all_fixed_point_directions_widths_encodings_fractions_aliases_and_native_oracle() {
    let mut memory = Mem::new();
    let mut cpu = Cpu::new(Some(&mut memory));
    let count = vectors::verify(|mut word, thumb, initial| {
        if thumb {
            word = word & 0xffffff
                | if word & 0x1000000 == 0 {
                    0xef000000
                } else {
                    0xff000000
                };
        }
        memory.load(
            0x1000,
            &if thumb { word.rotate_left(16) } else { word }.to_le_bytes(),
        );
        let mut context = CpuContext::new();
        context.extregs = initial;
        context.regs[15] = 0x1000;
        context.cpsr = 0xa00f0010 | if thumb { 32 } else { 0 };
        context.fpscr = 0x08c00000;
        cpu.swap_context(&mut context);
        let result = cpu.run_or_step(&mut memory, None);
        cpu.swap_context(&mut context);
        (
            matches!(result, CpuState::Normal),
            context.extregs,
            context.fpscr,
            context.cpsr,
            context.regs[15] - 0x1000,
        )
    });
    assert_eq!(count, 7680);
}
