/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! ARM/Thumb signed halfword multiply families and sticky overflow status.
use super::InterpreterCpu;
use crate::cpu::CpuState;

impl InterpreterCpu {
    pub(super) fn signed_half_multiply(
        &mut self,
        word: u32,
        pc: u32,
        thumb: bool,
    ) -> Option<CpuState> {
        // kind: 0=half*half, 1=word*half >>16, 2=long half*half.
        let (kind, accumulate, rd, ra, rn, rm, top_n, top_m) = if thumb {
            let group = word & 0xfff0_00c0;
            let kind = match group {
                0xfb10_0000 => 0,
                0xfb30_0000 if word & 0x20 == 0 => 1,
                0xfbc0_0080 => 2,
                _ => return None,
            };
            let ra = ((word >> 12) & 15) as usize;
            (
                kind,
                kind == 2 || ra != 15,
                ((word >> 8) & 15) as usize,
                ra,
                ((word >> 16) & 15) as usize,
                (word & 15) as usize,
                kind != 1 && word & 0x20 != 0,
                word & 0x10 != 0,
            )
        } else {
            if word & 0x0f90_0090 != 0x0100_0080 {
                return None;
            }
            let group = (word >> 21) & 3;
            let kind = if group == 1 {
                1
            } else if group == 2 {
                2
            } else {
                0
            };
            let accumulate = group == 0 || group == 2 || (group == 1 && word & 0x20 == 0);
            let ra = ((word >> 12) & 15) as usize;
            if !accumulate && ra != 0 {
                return None;
            }
            (
                kind,
                accumulate,
                ((word >> 16) & 15) as usize,
                ra,
                (word & 15) as usize,
                ((word >> 8) & 15) as usize,
                kind != 1 && word & 0x20 != 0,
                word & 0x40 != 0,
            )
        };
        if [rd, rn, rm].contains(&15)
            || (accumulate && ra == 15)
            || (kind == 2 && rd == ra)
            || (thumb && ([rd, rn, rm].contains(&13) || (accumulate && ra == 13)))
        {
            return None;
        }
        let half = |value: u32, top: bool| -> i64 {
            (if top { value >> 16 } else { value } as i16) as i64
        };
        // Capture every input before writing any destination: legal overlaps
        // include a destination that is also a multiplicand or accumulator.
        let n = self.get_reg(rn);
        let m = self.get_reg(rm);
        let product = if kind == 1 {
            ((n as i32 as i64) * half(m, top_m)) >> 16
        } else {
            half(n, top_n) * half(m, top_m)
        };
        if kind == 2 {
            let accumulator = (u64::from(self.get_reg(rd)) << 32) | u64::from(self.get_reg(ra));
            let result = accumulator.wrapping_add(product as u64);
            self.regs[ra] = result as u32;
            self.regs[rd] = (result >> 32) as u32;
        } else {
            let result = product
                + if accumulate {
                    self.get_reg(ra) as i32 as i64
                } else {
                    0
                };
            if accumulate && result != result as i32 as i64 {
                self.cpsr |= 1 << 27;
            }
            self.regs[rd] = result as u32;
        }
        self.regs[15] = pc.wrapping_add(4);
        Some(CpuState::Normal)
    }
}
