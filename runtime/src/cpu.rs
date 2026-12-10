/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */
//! Guest ARM32 execution. This build has exactly one CPU backend: interpretation.
//! No guest code is emitted as host machine code, ahead of time or at runtime.

use crate::abi::GuestFunction;
use crate::mem::{GuestUSize, Mem};
use std::time::{Duration, Instant};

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
    trace: Option<CpuTrace>,
}

struct CpuTrace {
    started: Instant,
    next_report: Instant,
    calls: u64,
    instructions: u64,
    svc_calls: u64,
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
            trace: if cfg!(target_os = "ios") || std::env::var_os("OLDNEWIOS_TRACE_CPU").is_some() {
                let now = Instant::now();
                Some(CpuTrace {
                    started: now,
                    next_report: now,
                    calls: 0,
                    instructions: 0,
                    svc_calls: 0,
                })
            } else {
                None
            },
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

    pub fn set_thread_pointer(&mut self, value: u32) {
        self.inner.set_thread_pointer(value);
    }

    pub fn sync_fast_tsd_symbols(&mut self, symbols: impl ExactSizeIterator<Item = &'static str>, base: u32, return_flag: u32) {
        self.inner.sync_fast_tsd_symbols(symbols, base, return_flag);
    }
    pub fn set_tsd_key_valid(&mut self, key: u32, valid: bool) { self.inner.set_tsd_key_valid(key, valid); }
    pub fn fast_tsd_calls(&self) -> u64 { self.inner.fast_tsd_calls() }
    pub fn fast_math_calls(&self) -> u64 { self.inner.fast_math_calls() }
    pub fn set_fast_tsd_enabled(&mut self, enabled: bool) { self.inner.set_fast_tsd_enabled(enabled); }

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
    pub fn run_or_step(&mut self, mem: &mut Mem, mut ticks: Option<&mut u64>) -> CpuState {
        let before = ticks.as_deref().copied().unwrap_or(1);
        let state = self.inner.run_or_step(mem, ticks.as_deref_mut());
        let used = before.saturating_sub(ticks.as_deref().copied().unwrap_or(0));
        let pc = self.inner.regs()[Self::PC];
        let lr = self.inner.regs()[Self::LR];
        let cpsr = self.inner.cpsr();
        if let Some(trace) = self.trace.as_mut() {
            trace.calls += 1;
            trace.instructions = trace.instructions.saturating_add(used);
            if matches!(state, CpuState::Svc(_)) {
                trace.svc_calls += 1;
            }
            // SVC is a normal hot-path boundary too: some applications make
            // hundreds of thousands of host calls per second. Sample the
            // reporting clock periodically, while reporting faults at once.
            if trace.calls & 255 == 0 || matches!(state, CpuState::Error(_)) {
                let now = Instant::now();
                if now >= trace.next_report || matches!(state, CpuState::Error(_)) {
                    trace.next_report = now + Duration::from_secs(1);
                    echo!("[CPU-PROGRESS] ms={} instructions={} host_calls={} pc={:#010x} lr={:#010x} cpsr={:#010x} state={:?} fast_tsd_calls={} fast_math_calls={}",
                        now.duration_since(trace.started).as_millis(), trace.instructions, trace.svc_calls, pc, lr, cpsr, state, self.inner.fast_tsd_calls(), self.inner.fast_math_calls());
                }
            }
        }
        state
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
