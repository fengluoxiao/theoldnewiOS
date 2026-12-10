//! Execute all DSP vectors in the native iOS27 host process.
use crate::{
    cpu::{Cpu, CpuContext, CpuState},
    Environment,
};
#[path = "oldnewios_ci_signed_half_vectors.rs"]
mod vectors;
pub(crate) fn run(env: &mut Environment) {
    let base = env.mem.alloc(4096);
    let mut cpu = Cpu::new(Some(&mut env.mem));
    let count = vectors::verify(|word, thumb, mut regs, cpsr| {
        env.mem.write(
            base.cast::<u32>(),
            if thumb { word.rotate_left(16) } else { word },
        );
        cpu.invalidate_cache_range(base.to_bits(), 4);
        regs[15] = base.to_bits();
        let mut context = CpuContext::new();
        context.regs = regs;
        context.cpsr = cpsr;
        cpu.swap_context(&mut context);
        let state = cpu.run_or_step(&mut env.mem, None);
        cpu.swap_context(&mut context);
        context.regs[15] = context.regs[15]
            .wrapping_sub(base.to_bits())
            .wrapping_add(0x1000);
        (
            matches!(state, CpuState::Normal),
            context.regs,
            context.cpsr,
        )
    });
    env.mem.free(base);
    assert!(count > 10000);
    eprintln!("[CI-SIGNED-HALF-TEST] native iOS27 {count} ARM/Thumb SMLA/SMUL/SMLAW/SMULW/SMLAL vectors match independent i128 arithmetic including overlaps and sticky Q");
}
