/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Shared ARM/Thumb Advanced SIMD integer families, independent of any app.
use super::vfp::{set_vector_lane, sign_extend_lane, vector_lane};
use super::InterpreterCpu;
use crate::cpu::CpuState;

impl InterpreterCpu {
    pub(super) fn neon_integer(&mut self, insn: u32, pc: u32, u: u32) -> Option<CpuState> {
        let rd = (((insn >> 22) & 1) << 4 | (insn >> 12) & 15) as usize;
        let rn = (((insn >> 7) & 1) << 4 | (insn >> 16) & 15) as usize;
        let rm = (((insn >> 5) & 1) << 4 | insn & 15) as usize;
        let q = (insn >> 6) & 1;
        let size = (insn >> 20) & 3;
        let op = (insn >> 8) & 15;
        let mut output = [0u64; 2];
        let output_registers;

        if u == 1 && insn & 0x00b3_0b10 == 0x00b0_0200 {
            // VPADDL/VPADAL: pair adjacent signed/unsigned source lanes into
            // double-width lanes, optionally accumulating modulo that width.
            let size = (insn >> 18) & 3;
            if size == 3 || (q != 0 && (rd | rm) & 1 != 0) { return None; }
            let width = 8 << size;
            output_registers = if q != 0 { 2 } else { 1 };
            let source = [self.get_dreg(rm), if q != 0 { self.get_dreg(rm + 1) } else { 0 }];
            let old = [self.get_dreg(rd), if q != 0 { self.get_dreg(rd + 1) } else { 0 }];
            let unsigned = insn & 0x80 != 0;
            for lane in 0..64 * output_registers / (width * 2) {
                let mut sum = 0i128;
                for index in [lane * 2, lane * 2 + 1] {
                    let value = vector_lane(&source, index, width);
                    sum += if unsigned { i128::from(value) } else { i128::from(sign_extend_lane(value, width)) };
                }
                let previous = if insn & 0x400 != 0 { vector_lane(&old, lane, width * 2) } else { 0 };
                set_vector_lane(&mut output, lane, width * 2, previous.wrapping_add(sum as u64));
            }
        } else if insn & 0x0080_0050 == 0x0080_0000 && matches!(op, 0..=3 | 5 | 7 | 8 | 10 | 12) && size < 3 {
            // VADDL/VADDW/VSUBL/VSUBW, VABDL/VABAL and VMULL/VMLAL/VMLSL.
            let wide_add = op <= 3 && op & 1 != 0;
            if rd & 1 != 0 || (wide_add && rn & 1 != 0) {
                return None;
            }
            let width = 8 << size;
            let a = [
                self.get_dreg(rn),
                if wide_add { self.get_dreg(rn + 1) } else { 0 },
            ];
            let b = [self.get_dreg(rm), 0];
            let old = [self.get_dreg(rd), self.get_dreg(rd + 1)];
            for lane in 0..64 / width {
                let a_width = if wide_add { width * 2 } else { width };
                let a = vector_lane(&a, lane, a_width);
                let b = vector_lane(&b, lane, width);
                let a = if u == 0 {
                    i128::from(sign_extend_lane(a, a_width))
                } else {
                    i128::from(a)
                };
                let b = if u == 0 {
                    i128::from(sign_extend_lane(b, width))
                } else {
                    i128::from(b)
                };
                let value = match op {
                    0 | 1 => (a + b) as u64,
                    2 | 3 => (a - b) as u64,
                    5 => vector_lane(&old, lane, width * 2).wrapping_add((a - b).unsigned_abs() as u64),
                    7 => (a - b).unsigned_abs() as u64,
                    8 => vector_lane(&old, lane, width * 2).wrapping_add((a * b) as u64),
                    10 => vector_lane(&old, lane, width * 2).wrapping_sub((a * b) as u64),
                    12 => (a * b) as u64,
                    _ => unreachable!(),
                };
                set_vector_lane(&mut output, lane, width * 2, value);
            }
            output_registers = 2;
        } else if insn & 0x0080_0050 == 0x0080_0040
            && matches!(op, 2 | 6 | 10)
            && matches!(size, 1 | 2)
        {
            // Widening VMULL/VMLAL/VMLSL by a scalar lane. U is signedness;
            // unlike same-width scalar multiply, bit6 does not select D/Q.
            if rd & 1 != 0 { return None; }
            let width = 8 << size;
            let (scalar_reg, scalar_lane) = if size == 1 {
                ((insn & 7) as usize, (((insn >> 5) & 1) << 1) | ((insn >> 3) & 1))
            } else {
                ((insn & 15) as usize, (insn >> 5) & 1)
            };
            let scalar = vector_lane(&[self.get_dreg(scalar_reg), 0], scalar_lane, width);
            let scalar = if u == 0 { i128::from(sign_extend_lane(scalar, width)) } else { i128::from(scalar) };
            // Snapshot all operands before writing any destination lane.
            let source = [self.get_dreg(rn), 0];
            let old = [self.get_dreg(rd), self.get_dreg(rd + 1)];
            for lane in 0..64 / width {
                let value = vector_lane(&source, lane, width);
                let value = if u == 0 { i128::from(sign_extend_lane(value, width)) } else { i128::from(value) };
                let product = (value * scalar) as u64;
                let value = match op {
                    2 => vector_lane(&old, lane, width * 2).wrapping_add(product),
                    6 => vector_lane(&old, lane, width * 2).wrapping_sub(product),
                    _ => product,
                };
                set_vector_lane(&mut output, lane, width * 2, value);
            }
            output_registers = 2;
        } else if insn & 0x0080_0050 == 0x0080_0040
            && matches!(op, 0 | 4 | 8)
            && matches!(size, 1 | 2)
        {
            // Integer VMUL/VMLA/VMLS by scalar. U selects D versus Q here.
            let quad = u == 1;
            if quad && (rd | rn) & 1 != 0 {
                return None;
            }
            let width = 8 << size;
            let (scalar_reg, scalar_lane) = if size == 1 {
                (
                    (insn & 7) as usize,
                    (((insn >> 5) & 1) << 1) | ((insn >> 3) & 1),
                )
            } else {
                ((insn & 15) as usize, (insn >> 5) & 1)
            };
            let scalar = vector_lane(&[self.get_dreg(scalar_reg), 0], scalar_lane, width);
            let a = [
                self.get_dreg(rn),
                if quad { self.get_dreg(rn + 1) } else { 0 },
            ];
            let old = [
                self.get_dreg(rd),
                if quad { self.get_dreg(rd + 1) } else { 0 },
            ];
            for lane in 0..if quad { 128 / width } else { 64 / width } {
                let product = vector_lane(&a, lane, width).wrapping_mul(scalar);
                let result = match op {
                    0 => vector_lane(&old, lane, width).wrapping_add(product),
                    4 => vector_lane(&old, lane, width).wrapping_sub(product),
                    _ => product,
                };
                set_vector_lane(&mut output, lane, width, result);
            }
            output_registers = if quad { 2 } else { 1 };
        } else if insn & 0x0080_0010 == 0 && op <= 2 && size < 3 {
            // VHADD/VRHADD/VHSUB: retain the carry/borrow until after halving.
            if q == 1 && (rd | rn | rm) & 1 != 0 {
                return None;
            }
            let width = 8 << size;
            let a = [
                self.get_dreg(rn),
                if q == 1 { self.get_dreg(rn + 1) } else { 0 },
            ];
            let b = [
                self.get_dreg(rm),
                if q == 1 { self.get_dreg(rm + 1) } else { 0 },
            ];
            for lane in 0..if q == 1 { 128 / width } else { 64 / width } {
                let a = vector_lane(&a, lane, width);
                let b = vector_lane(&b, lane, width);
                let a = if u == 0 {
                    i128::from(sign_extend_lane(a, width))
                } else {
                    i128::from(a)
                };
                let b = if u == 0 {
                    i128::from(sign_extend_lane(b, width))
                } else {
                    i128::from(b)
                };
                let value = if op == 2 {
                    a - b
                } else {
                    a + b + i128::from(op == 1)
                };
                set_vector_lane(&mut output, lane, width, (value >> 1) as u64);
            }
            output_registers = if q == 1 { 2 } else { 1 };
        } else if insn & 0x0080_0050 == 0x0000_0010 && op == 11 && u == 0 && size < 3 {
            // VPADD.I8/I16/I32: adjacent pairs in Dn then adjacent pairs in Dm.
            let width = 8 << size;
            let a = [self.get_dreg(rn), 0];
            let b = [self.get_dreg(rm), 0];
            let pairs = 32 / width;
            for (index, source) in [&a, &b].into_iter().enumerate() {
                for lane in 0..pairs {
                    let value = vector_lane(source, lane * 2, width).wrapping_add(vector_lane(
                        source,
                        lane * 2 + 1,
                        width,
                    ));
                    set_vector_lane(&mut output, index as u32 * pairs + lane, width, value);
                }
            }
            output_registers = 1;
        } else if u == 1 && insn & 0x00bf_0f90 == 0x00b0_0580 {
            // Register VMVN (all bits), separate from modified-immediate VMVN.
            if q == 1 && (rd | rm) & 1 != 0 {
                return None;
            }
            output = [
                !self.get_dreg(rm),
                if q == 1 { !self.get_dreg(rm + 1) } else { 0 },
            ];
            output_registers = if q == 1 { 2 } else { 1 };
        } else if insn & 0x0080_0090 == 0x0080_0010 && matches!(op, 8 | 9) {
            // VSHRN/VRSHRN, VQSHRN/VQRSHRN, VQSHRUN/VQRSHRUN.
            // Bit6 selects rounding, not Q; source is always Q, destination D.
            let imm = (insn >> 16) & 63;
            if imm < 8 || rm & 1 != 0 {
                return None;
            }
            let width = 1u32 << (31 - imm.leading_zeros());
            let shift = 2 * width - imm;
            let rounding = if q == 1 { 1i128 << (shift - 1) } else { 0 };
            let source = [self.get_dreg(rm), self.get_dreg(rm + 1)];
            let saturate = op == 9 || u == 1;
            let unsigned_output = u == 1;
            let signed_input = op == 8 || u == 0;
            let (minimum, maximum) = if unsigned_output {
                (0, (1i128 << width) - 1)
            } else {
                (-(1i128 << (width - 1)), (1i128 << (width - 1)) - 1)
            };
            for lane in 0..64 / width {
                let raw = vector_lane(&source, lane, width * 2);
                let value = if signed_input {
                    i128::from(sign_extend_lane(raw, width * 2))
                } else {
                    i128::from(raw)
                };
                let shifted = (value + rounding) >> shift;
                let value = if saturate {
                    let clipped = shifted.clamp(minimum, maximum);
                    if clipped != shifted {
                        self.fpscr |= 1 << 27;
                    }
                    clipped
                } else {
                    shifted
                };
                set_vector_lane(&mut output, lane, width, value as u64);
            }
            output_registers = 1;
        } else {
            return None;
        }
        self.set_dreg(rd, output[0]);
        if output_registers == 2 {
            self.set_dreg(rd + 1, output[1]);
        }
        self.regs[15] = pc.wrapping_add(4);
        Some(CpuState::Normal)
    }
}
