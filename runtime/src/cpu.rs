/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */
//! Guest ARM32 execution. This build has exactly one CPU backend: interpretation.
//! No guest code is emitted as host machine code, ahead of time or at runtime.

use crate::abi::GuestFunction;
use crate::mem::{GuestUSize, Mem};

#[path = "cpu/interpreter/mod.rs"]
mod interpreter;
pub use interpreter::CpuContext;

type VAddr = u32;

#[derive(Debug)]
pub enum CpuState {
    Normal,
    Svc(u32),
    Error(CpuError),
}

#[derive(Debug, Clone, PartialEq)]
pub enum CpuError {
    MemoryError,
    UndefinedInstruction,
    Breakpoint,
}

pub struct Cpu {
    inner: Box<interpreter::InterpreterCpu>,
}

impl Cpu {
    pub const SP: usize = 13;
    pub const LR: usize = 14;
    pub const PC: usize = 15;
    pub const CPSR_THUMB: u32 = 0x20;
    pub const CPSR_USER_MODE: u32 = 0x10;

    // Retains the interface expected by touchHLE. No executable mappings or
    // direct-memory JIT fast paths exist, even when this argument is Some.
    pub fn new(memory: Option<&mut Mem>) -> Self {
        let null_pages = memory.map_or(0, |mem| mem.null_segment_size() / 4096);
        Self {
            inner: interpreter::InterpreterCpu::new(null_pages),
        }
    }

    pub fn regs(&self) -> &[u32; 16] {
        self.inner.regs()
    }

    pub fn regs_mut(&mut self) -> &mut [u32; 16] {
        self.inner.regs_mut()
    }

    pub fn cpsr(&self) -> u32 {
        self.inner.cpsr()
    }

    pub fn last_instruction_address(&self) -> u32 {
        self.inner.last_instruction_address()
    }

    pub fn set_cpsr(&mut self, value: u32) {
        self.inner.set_cpsr(value);
    }

    pub fn swap_context(&mut self, context: &mut CpuContext) {
        self.inner.swap_context(context);
    }

    pub fn pc_with_thumb_bit(&self) -> GuestFunction {
        GuestFunction::from_addr_and_thumb_flag(
            self.regs()[Self::PC],
            self.cpsr() & Self::CPSR_THUMB != 0,
        )
    }

    pub fn branch(&mut self, function: GuestFunction) {
        self.regs_mut()[Self::PC] = function.addr_without_thumb_bit();
        let cpsr = (self.cpsr() & !Self::CPSR_THUMB)
            | if function.is_thumb() {
                Self::CPSR_THUMB
            } else {
                0
            };
        self.set_cpsr(cpsr);
    }

    pub fn branch_with_link(
        &mut self,
        function: GuestFunction,
        return_to: GuestFunction,
    ) -> (GuestFunction, GuestFunction) {
        let previous_pc = self.pc_with_thumb_bit();
        let previous_lr = GuestFunction::from_addr_with_thumb_bit(self.regs()[Self::LR]);
        self.branch(function);
        self.regs_mut()[Self::LR] = return_to.addr_with_thumb_bit();
        (previous_pc, previous_lr)
    }

    pub fn invalidate_cache_range(&mut self, base: VAddr, size: GuestUSize) {
        // The linker may rewrite guest stubs. Interpretation fetches the new
        // bytes directly; no translated machine-code cache needs invalidation.
        self.inner.invalidate_cache_range(base, size);
    }

    #[must_use]
    pub fn run_or_step(&mut self, mem: &mut Mem, ticks: Option<&mut u64>) -> CpuState {
        self.inner.run_or_step(mem, ticks)
    }

    pub fn dump_regs(&self) {
        Self::echo_regs(self.regs());
    }

    pub fn echo_regs(regs: &[u32; 16]) {
        let _ = std::panic::catch_unwind(|| {
            for row in 0..4 {
                echo!(
                    "R{}={:#010x} R{}={:#010x} R{}={:#010x} R{}={:#010x}",
                    row * 4,
                    regs[row * 4],
                    row * 4 + 1,
                    regs[row * 4 + 1],
                    row * 4 + 2,
                    regs[row * 4 + 2],
                    row * 4 + 3,
                    regs[row * 4 + 3]
                );
            }
        });
    }
}
