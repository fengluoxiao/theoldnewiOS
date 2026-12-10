/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Advanced SIMD VCVT between F32 and signed/unsigned fixed point.
use super::{
    neon_float::round,
    vfp::{set_vector_lane, vector_lane},
    InterpreterCpu,
};
use crate::cpu::CpuState;

impl InterpreterCpu {
    pub(super) fn neon_fixed(
        &mut self,
        instruction: u32,
        pc: u32,
        unsigned: u32,
    ) -> Option<CpuState> {
        if instruction & 0x0080_0e90 != 0x0080_0e10 {
            return None;
        }
        let immediate = (instruction >> 16) & 63;
        if immediate < 32 {
            return None;
        }
        let fraction = 64 - immediate;
        let quad = instruction & 64 != 0;
        let destination = (((instruction >> 22) & 1) * 16 + ((instruction >> 12) & 15)) as usize;
        let source = (((instruction >> 5) & 1) * 16 + (instruction & 15)) as usize;
        if quad && (destination | source) & 1 != 0 {
            return None;
        }
        let source = [
            self.get_dreg(source),
            if quad { self.get_dreg(source + 1) } else { 0 },
        ];
        let mut output = [0; 2];
        let mut flags = 0;
        let scale = (1u64 << fraction) as f64;
        for lane in 0..if quad { 4 } else { 2 } {
            let raw = vector_lane(&source, lane, 32) as u32;
            let converted = if instruction & 0x100 == 0 {
                let integer = if unsigned != 0 {
                    raw as f64
                } else {
                    raw as i32 as f64
                };
                round(integer / scale, false, &mut flags)
            } else {
                let absolute = raw & 0x7fff_ffff;
                // SIMD standard mode flushes input denormals and reports IDC.
                let value = if absolute != 0 && absolute < 0x0080_0000 {
                    flags |= 0x80;
                    f32::from_bits(raw & 0x8000_0000)
                } else {
                    f32::from_bits(raw)
                };
                if value.is_nan() {
                    flags |= 1;
                    0
                } else {
                    let scaled = f64::from(value) * scale;
                    let truncated = scaled.trunc();
                    let (minimum, maximum) = if unsigned != 0 {
                        (0.0, u32::MAX as f64)
                    } else {
                        (i32::MIN as f64, i32::MAX as f64)
                    };
                    if truncated < minimum || truncated > maximum {
                        flags |= 1;
                        if unsigned != 0 {
                            truncated as u32
                        } else {
                            truncated as i32 as u32
                        }
                    } else {
                        if truncated != scaled {
                            flags |= 0x10;
                        }
                        if unsigned != 0 {
                            truncated as u32
                        } else {
                            truncated as i32 as u32
                        }
                    }
                }
            };
            set_vector_lane(&mut output, lane, 32, u64::from(converted));
        }
        self.set_dreg(destination, output[0]);
        if quad {
            self.set_dreg(destination + 1, output[1]);
        }
        self.fpscr |= flags;
        self.regs[15] = pc.wrapping_add(4);
        Some(CpuState::Normal)
    }
}
