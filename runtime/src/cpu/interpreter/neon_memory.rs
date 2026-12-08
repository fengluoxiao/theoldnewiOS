/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! VLD1/2/3/4 and VST1/2/3/4 structures, lanes, and load replication.
use super::vfp::{set_vector_lane, vector_lane};
use super::InterpreterCpu;
use crate::{
    cpu::{CpuError, CpuState},
    mem::Mem,
};

impl InterpreterCpu {
    fn neon_read_element(&self, mem: &Mem, address: u32, width: u32) -> Option<u64> {
        match width {
            8 => self.data_r_u8(mem, address).map(u64::from),
            16 => self.data_r_u16(mem, address).map(u64::from),
            32 => self.data_r_u32(mem, address).map(u64::from),
            64 => Some(
                u64::from(self.data_r_u32(mem, address)?)
                    | (u64::from(self.data_r_u32(mem, address.wrapping_add(4))?) << 32),
            ),
            _ => unreachable!(),
        }
    }
    fn neon_write_element(&self, mem: &mut Mem, address: u32, width: u32, value: u64) -> bool {
        match width {
            8 => self.data_w_u8(mem, address, value as u8),
            16 => self.data_w_u16(mem, address, value as u16),
            32 => self.data_w_u32(mem, address, value as u32),
            64 => {
                self.data_w_u32(mem, address, value as u32)
                    && self.data_w_u32(mem, address.wrapping_add(4), (value >> 32) as u32)
            }
            _ => unreachable!(),
        }
    }
    pub(super) fn neon_memory(&mut self, insn: u32, pc: u32, mem: &mut Mem) -> Option<CpuState> {
        let load = insn & (1 << 21) != 0;
        let rn = ((insn >> 16) & 15) as usize;
        let rm = (insn & 15) as usize;
        let d = (((insn >> 22) & 1) << 4 | ((insn >> 12) & 15)) as usize;
        if rn == 15 {
            return None;
        }
        let base = self.get_reg(rn);
        let register_increment = self.get_reg(rm);
        let mut address = base;
        if insn & (1 << 23) == 0 {
            let kind = (insn >> 8) & 15;
            let size = (insn >> 6) & 3;
            let (structures, registers, increment) = match kind {
                0 => (4, 1, 1),
                1 => (4, 1, 2),
                2 => (1, 4, 1),
                3 => (2, 2, 2),
                4 => (3, 1, 1),
                5 => (3, 1, 2),
                6 => (1, 3, 1),
                7 => (1, 1, 1),
                8 => (2, 1, 1),
                9 => (2, 1, 2),
                10 => (1, 2, 1),
                _ => return None,
            };
            if d + (structures - 1) * increment + registers > 32 || (size == 3 && structures != 1) {
                return None;
            }
            let width = 8 << size;
            for register in 0..registers {
                if structures == 1 {
                    // VLD1/VST1 multiple registers are contiguous regardless
                    // of element size. Keep the existing two-word fast path.
                    if load {
                        let Some(value) = self.neon_read_element(mem, address, 64) else {
                            self.regs[15] = pc.wrapping_add(4);
                            return Some(CpuState::Error(CpuError::MemoryError));
                        };
                        self.set_dreg(d + register, value);
                    } else if !self.neon_write_element(
                        mem,
                        address,
                        64,
                        self.get_dreg(d + register),
                    ) {
                        self.regs[15] = pc.wrapping_add(4);
                        return Some(CpuState::Error(CpuError::MemoryError));
                    }
                    address = address.wrapping_add(8);
                    continue;
                }
                for lane in 0..64 / width {
                    for structure in 0..structures {
                        let dn = d + structure * increment + register;
                        let mut vector = [self.get_dreg(dn), 0];
                        if load {
                            let Some(value) = self.neon_read_element(mem, address, width) else {
                                self.regs[15] = pc.wrapping_add(4);
                                return Some(CpuState::Error(CpuError::MemoryError));
                            };
                            set_vector_lane(&mut vector, lane, width, value);
                            self.set_dreg(dn, vector[0]);
                        } else if !self.neon_write_element(
                            mem,
                            address,
                            width,
                            vector_lane(&vector, lane, width),
                        ) {
                            self.regs[15] = pc.wrapping_add(4);
                            return Some(CpuState::Error(CpuError::MemoryError));
                        }
                        address = address.wrapping_add(width / 8);
                    }
                }
            }
        } else {
            let structures = (((insn >> 8) & 3) + 1) as usize;
            let size = (insn >> 10) & 3;
            let replicate = size == 3;
            if replicate && !load {
                return None;
            }
            let size = if replicate { (insn >> 6) & 3 } else { size };
            if size == 3 {
                return None;
            }
            let width = 8 << size;
            let t = if replicate {
                ((insn >> 5) & 1) as usize
            } else if size == 0 {
                0
            } else {
                ((insn >> (4 + size)) & 1) as usize
            };
            let increment = if replicate && structures == 1 {
                1
            } else {
                1 + t
            };
            let copies = if replicate && structures == 1 {
                1 + t
            } else {
                1
            };
            if d + (structures - 1) * increment + copies > 32 {
                return None;
            }
            let lane = (insn >> (5 + size)) & ((8 >> size) - 1);
            for structure in 0..structures {
                let dn = d + structure * increment;
                if load {
                    let Some(value) = self.neon_read_element(mem, address, width) else {
                        self.regs[15] = pc.wrapping_add(4);
                        return Some(CpuState::Error(CpuError::MemoryError));
                    };
                    let mut vector = [self.get_dreg(dn), 0];
                    if replicate {
                        for lane in 0..64 / width {
                            set_vector_lane(&mut vector, lane, width, value);
                        }
                    } else {
                        set_vector_lane(&mut vector, lane, width, value);
                    }
                    for copy in 0..copies {
                        self.set_dreg(dn + copy, vector[0]);
                    }
                } else {
                    let value = vector_lane(&[self.get_dreg(dn), 0], lane, width);
                    if !self.neon_write_element(mem, address, width, value) {
                        self.regs[15] = pc.wrapping_add(4);
                        return Some(CpuState::Error(CpuError::MemoryError));
                    }
                }
                address = address.wrapping_add(width / 8);
            }
        }
        if rm != 15 {
            self.regs[rn] = if rm == 13 {
                address
            } else {
                base.wrapping_add(register_increment)
            };
        }
        self.regs[15] = pc.wrapping_add(4);
        Some(CpuState::Normal)
    }
}
