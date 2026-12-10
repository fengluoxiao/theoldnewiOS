//! Run the production interpreter vectors and hardware oracle inside iOS27.
use crate::{
    cpu::{Cpu, CpuContext, CpuState},
    Environment,
};
#[path = "oldnewios_ci_neon_fixed_vectors.rs"]
mod vectors;
pub(crate) fn run(env: &mut Environment) {
    let base = env.mem.alloc(4096);
    let mut cpu = Cpu::new(Some(&mut env.mem));
    let count = vectors::verify(|mut word, thumb, initial| {
        if thumb {
            word = word & 0xffffff
                | if word & 0x1000000 == 0 {
                    0xef000000
                } else {
                    0xff000000
                };
        }
        env.mem.write(
            base.cast::<u32>(),
            if thumb { word.rotate_left(16) } else { word },
        );
        cpu.invalidate_cache_range(base.to_bits(), 4);
        let mut context = CpuContext::new();
        context.extregs = initial;
        context.regs[15] = base.to_bits();
        context.cpsr = 0xa00f0010 | if thumb { 32 } else { 0 };
        context.fpscr = 0x08c00000;
        cpu.swap_context(&mut context);
        let result = cpu.run_or_step(&mut env.mem, None);
        cpu.swap_context(&mut context);
        (
            matches!(result, CpuState::Normal),
            context.extregs,
            context.fpscr,
            context.cpsr,
            context.regs[15] - base.to_bits(),
        )
    });
    env.mem.free(base);
    assert_eq!(count, 7680);
    eprintln!("[CI-NEON-FIXED-TEST] native iOS27 production interpreter and A64 hardware agree on7680 fixed/F32 signed/unsigned conversions, both directions, ARM/Thumb, D/Q, every fraction1..32, alias/high-register guards, exceptions and invalid encodings");
}
