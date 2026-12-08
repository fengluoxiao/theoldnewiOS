//! Offline instruction inventory helper. Uses the production interpreter, one
//! isolated instruction at a time; acceptance does not establish correctness.
use oldnewios_cpu_tests::{
    cpu::{Cpu, CpuContext, CpuError, CpuState},
    mem::Mem,
};
use std::io::{self, BufRead, Write};

fn condition_flags(cond: u32) -> u32 {
    // Select flags which force a conditional A32 instruction to execute.
    for nzcv in 0u32..16 {
        let (n, z, c, v) = (nzcv & 8 != 0, nzcv & 4 != 0, nzcv & 2 != 0, nzcv & 1 != 0);
        let passes = match cond {
            0 => z,
            1 => !z,
            2 => c,
            3 => !c,
            4 => n,
            5 => !n,
            6 => v,
            7 => !v,
            8 => c && !z,
            9 => !c || z,
            10 => n == v,
            11 => n != v,
            12 => !z && n == v,
            13 => z || n != v,
            _ => true,
        };
        if passes {
            return nzcv << 28;
        }
    }
    unreachable!()
}

fn classify(thumb: bool, bytes: &[u8]) -> &'static str {
    let mut mem = Mem::new();
    mem.load(0x1000, bytes);
    let mut cpu = Cpu::new(Some(&mut mem));
    let mut context = CpuContext::new();
    context.regs.fill(0x4000);
    context.regs[15] = 0x1000;
    context.cpsr = Cpu::CPSR_USER_MODE
        | if thumb {
            Cpu::CPSR_THUMB
        } else {
            condition_flags(u32::from_le_bytes(bytes.try_into().unwrap()) >> 28)
        };
    cpu.swap_context(&mut context);
    match cpu.run_or_step(&mut mem, None) {
        CpuState::Normal | CpuState::Svc(_) => "accepted",
        CpuState::Error(CpuError::UndefinedInstruction) => "undefined",
        CpuState::Error(CpuError::MemoryError) => "memory_limited",
        CpuState::Error(CpuError::Breakpoint) => "breakpoint",
    }
}

fn main() {
    std::panic::set_hook(Box::new(|_| {}));
    let mut out = io::BufWriter::new(io::stdout().lock());
    for line in io::stdin().lock().lines() {
        let line = line.unwrap();
        let (mode, hex) = line.split_once(' ').expect("mode and instruction bytes");
        assert!(mode == "arm" || mode == "thumb");
        assert!(hex.len() == 8 || (mode == "thumb" && hex.len() == 4));
        let bytes: Vec<u8> = hex
            .as_bytes()
            .chunks_exact(2)
            .map(|chunk| u8::from_str_radix(std::str::from_utf8(chunk).unwrap(), 16).unwrap())
            .collect();
        let result = std::panic::catch_unwind(|| classify(mode == "thumb", &bytes))
            .unwrap_or("execution_panicked");
        writeln!(out, "{result}").unwrap();
    }
}
