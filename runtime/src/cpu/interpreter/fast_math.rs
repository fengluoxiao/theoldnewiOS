//! Pure scalar libm calls at registered host imports, with Darwin soft-float ABI.
//! No instruction pattern, guest address, executable cache or generated code.
use super::{CpuState, InterpreterCpu, CPSR_THUMB, PC};

pub(super) fn binding(symbol: &str) -> u8 {
    match symbol {
        "_floorf" => 8,
        "_ceilf" => 9,
        "_truncf" => 10,
        "_roundf" => 11,
        "_floor" => 12,
        "_ceil" => 13,
        "_trunc" => 14,
        "_round" => 15,
        _ => 0,
    }
}
impl InterpreterCpu {
    pub(super) fn handle_fast_math(&mut self, svc: u32, kind: u8) -> CpuState {
        // These operations are independent of the rounding mode and cannot
        // fail with a domain/range error. Darwin preserves errno, including
        // for infinities and NaNs. Keep all non-result registers untouched.
        if kind < 12 {
            let value = f32::from_bits(self.regs[0]);
            let result = match kind {
                8 => value.floor(),
                9 => value.ceil(),
                10 => value.trunc(),
                11 => value.round(),
                _ => unreachable!(),
            };
            self.regs[0] = result.to_bits();
        } else {
            let value = f64::from_bits(u64::from(self.regs[0]) | (u64::from(self.regs[1]) << 32));
            let result = match kind {
                12 => value.floor(),
                13 => value.ceil(),
                14 => value.trunc(),
                15 => value.round(),
                _ => unreachable!(),
            }
            .to_bits();
            self.regs[0] = result as u32;
            self.regs[1] = (result >> 32) as u32;
        }
        self.fast_tsd.math_calls += 1;
        if svc & self.fast_tsd.return_flag != 0 {
            let lr = self.regs[14];
            self.regs[PC] = lr & !1;
            self.cpsr = (self.cpsr & !CPSR_THUMB) | if lr & 1 != 0 { CPSR_THUMB } else { 0 };
        }
        CpuState::Normal
    }
}
