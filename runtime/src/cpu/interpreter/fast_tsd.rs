//! Execute pure pthread TSD leaf APIs at their registered host SVC boundary.
//! No guest addresses, instruction substitutions, or generated code are used.
use super::{CpuError, CpuState, InterpreterCpu, Mem, CPSR_THUMB, PC};

pub(super) struct FastTsd {
    bindings: Vec<u8>,
    bound_symbols: usize,
    valid: [u32; 24],
    pub(super) return_flag: u32,
    enabled: bool,
    pub(super) calls: u64,
    pub(super) math_calls: u64,
}
impl Default for FastTsd {
    fn default() -> Self {
        let mut valid = [0; 24];
        valid[..8].fill(u32::MAX); // Darwin's reserved keys 0..255.
        Self {
            bindings: Vec::new(),
            bound_symbols: 0,
            valid,
            return_flag: 0,
            enabled: true,
            calls: 0,
            math_calls: 0,
        }
    }
}
impl InterpreterCpu {
    pub fn sync_fast_tsd_symbols(
        &mut self,
        symbols: impl ExactSizeIterator<Item = &'static str>,
        base: u32,
        return_flag: u32,
    ) {
        let count = symbols.len();
        if count == self.fast_tsd.bound_symbols {
            return;
        }
        assert!(count >= self.fast_tsd.bound_symbols);
        self.fast_tsd.return_flag = return_flag;
        for (index, symbol) in symbols.enumerate().skip(self.fast_tsd.bound_symbols) {
            let kind = match symbol {
                "_pthread_getspecific" => 1,
                "_pthread_setspecific" => 2,
                _ => super::fast_math::binding(symbol),
            };
            if kind == 0 { continue; }
            let svc = base as usize + index;
            assert!(svc < return_flag as usize);
            self.fast_tsd.bindings.resize(svc + 1, 0);
            self.fast_tsd.bindings[svc] = kind;
        }
        self.fast_tsd.bound_symbols = count;
    }
    pub fn set_tsd_key_valid(&mut self, key: u32, valid: bool) {
        assert!((256..768).contains(&key));
        let word = &mut self.fast_tsd.valid[(key / 32) as usize];
        let mask = 1 << (key % 32);
        if valid {
            *word |= mask;
        } else {
            *word &= !mask;
        }
    }
    pub fn set_fast_tsd_enabled(&mut self, enabled: bool) {
        self.fast_tsd.enabled = enabled;
    }
    pub fn fast_tsd_calls(&self) -> u64 {
        self.fast_tsd.calls
    }
    pub fn fast_math_calls(&self) -> u64 { self.fast_tsd.math_calls }

    pub(super) fn handle_fast_tsd(&mut self, mem: &mut Mem, state: CpuState) -> CpuState {
        let CpuState::Svc(svc) = state else {
            return state;
        };
        if !self.fast_tsd.enabled {
            return CpuState::Svc(svc);
        }
        let kind = self
            .fast_tsd
            .bindings
            .get((svc & !self.fast_tsd.return_flag) as usize)
            .copied()
            .unwrap_or(0);
        if kind == 0 {
            return CpuState::Svc(svc);
        }
        if kind >= 8 { return self.handle_fast_math(svc, kind); }
        let key = self.regs[0];
        let valid = key < 768 && self.fast_tsd.valid[(key / 32) as usize] & (1 << (key % 32)) != 0;
        // A valid table is created by the canonical API on first use. A context
        // switch restores the same TPIDRURO that inline guest MRC users read.
        if valid && self.tpidruro == 0 {
            return CpuState::Svc(svc);
        }
        self.fast_tsd.calls += 1;
        if !valid {
            self.regs[0] = if kind == 1 { 0 } else { 22 }; // NULL / EINVAL.
        } else {
            let Some(address) = self.tpidruro.checked_add(key * 4) else {
                return CpuState::Error(CpuError::MemoryError);
            };
            if kind == 1 {
                let Some(value) = self.data_r_u32(mem, address) else {
                    return CpuState::Error(CpuError::MemoryError);
                };
                self.regs[0] = value;
            } else {
                if !self.data_w_u32(mem, address, self.regs[1]) {
                    return CpuState::Error(CpuError::MemoryError);
                }
                self.regs[0] = 0;
            }
        }
        // Four-byte lazy stubs encode their return in the SVC flag. Ordinary
        // eight-byte stubs execute their original following BX LR instruction.
        if svc & self.fast_tsd.return_flag != 0 {
            let lr = self.regs[14];
            self.regs[PC] = lr & !1;
            self.cpsr = (self.cpsr & !CPSR_THUMB) | if lr & 1 != 0 { CPSR_THUMB } else { 0 };
        }
        CpuState::Normal
    }
}
