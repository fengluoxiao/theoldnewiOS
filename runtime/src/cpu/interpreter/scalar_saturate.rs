/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! SSAT/USAT and SSAT16/USAT16, including sticky CPSR.Q and pre-saturation
//! shifts. The unsigned variants still interpret their input as signed.
use super::InterpreterCpu;
use crate::cpu::CpuState;

impl InterpreterCpu {
    pub(super) fn scalar_saturate(&mut self, word: u32, pc: u32, thumb: bool) -> Option<CpuState> {
        let (rd, rn, unsigned, half, width, asr, amount) = if thumb {
            if word & 0xff508020 != 0xf3000000 {
                return None;
            }
            let unsigned = word & 0x800000 != 0;
            let asr = word & 0x200000 != 0;
            let amount = ((word >> 12) & 7) * 4 + ((word >> 6) & 3);
            let half = asr && amount == 0;
            if half && word & 16 != 0 {
                return None;
            }
            (
                ((word >> 8) & 15) as usize,
                ((word >> 16) & 15) as usize,
                unsigned,
                half,
                (word & if half { 15 } else { 31 }) + u32::from(!unsigned),
                asr,
                amount,
            )
        } else {
            let half = word & 0x0fb00ff0 == 0x06a00f30;
            if !half && word & 0x0fa00030 != 0x06a00010 {
                return None;
            }
            let unsigned = word & 0x400000 != 0;
            let asr = word & 64 != 0;
            let amount = (word >> 7) & 31;
            (
                ((word >> 12) & 15) as usize,
                (word & 15) as usize,
                unsigned,
                half,
                ((word >> 16) & if half { 15 } else { 31 }) + u32::from(!unsigned),
                asr,
                if asr && amount == 0 { 32 } else { amount },
            )
        };
        if rd == 15 || rn == 15 || (thumb && (rd == 13 || rn == 13)) {
            return None;
        }
        let source = self.get_reg(rn);
        let mut saturated = false;
        let mut clip = |value: i64| -> u32 {
            let (min, max) = if unsigned {
                (0, (1i64 << width) - 1)
            } else {
                (-(1i64 << (width - 1)), (1i64 << (width - 1)) - 1)
            };
            let clipped = value.clamp(min, max);
            saturated |= clipped != value;
            clipped as u32
        };
        self.regs[rd] = if half {
            let low = clip((source as i16) as i64) & 0xffff;
            let high = clip(((source >> 16) as i16) as i64) & 0xffff;
            low | (high << 16)
        } else {
            let shifted = if asr {
                if amount == 32 {
                    ((source as i32) >> 31) as u32
                } else {
                    ((source as i32) >> amount) as u32
                }
            } else {
                source.wrapping_shl(amount)
            };
            clip((shifted as i32) as i64)
        };
        if saturated {
            self.cpsr |= 1 << 27;
        }
        self.regs[15] = pc.wrapping_add(4);
        Some(CpuState::Normal)
    }
}
