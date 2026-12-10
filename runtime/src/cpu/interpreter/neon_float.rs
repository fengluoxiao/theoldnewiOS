/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! ARMv7 standard-mode SIMD floating point, including reciprocal estimates.
//! Implements the Arm FPRecipEstimate/FPRSqrtEstimate integer algorithms.
//! VRECPS/VRSQRTS round their product first; A64's fused step instructions
//! cannot replace them. All controls are guest-independent RNE/FZ/DN.
use super::{
    vfp::{set_vector_lane, vector_lane},
    InterpreterCpu,
};
use crate::cpu::CpuState;

const SIGN: u32 = 0x80000000;
const INF: u32 = 0x7f800000;
const NAN: u32 = 0x7fc00000;
const MIN_NORMAL: f64 = 1.1754943508222875e-38;

fn unpack(bits: u32, flags: &mut u32) -> u32 {
    let abs = bits & !SIGN;
    if abs > 0 && abs < 0x800000 {
        *flags |= 0x80;
        bits & SIGN
    } else {
        if abs > INF && bits & 0x400000 == 0 {
            *flags |= 1;
        }
        bits
    }
}

// No native float-to-float cast controls the rounding: extract the f64
// significand and perform round-to-nearest-even in integer arithmetic.
pub(super) fn round(value: f64, lost: bool, flags: &mut u32) -> u32 {
    let bits = value.to_bits();
    let sign = ((bits >> 32) as u32) & SIGN;
    if value == 0.0 {
        return sign;
    }
    let exp = ((bits >> 52) & 0x7ff) as i32 - 1023;
    if value.abs() < MIN_NORMAL {
        *flags |= 8;
        return sign;
    }
    let mantissa = (bits & 0x000fffffffffffff) | (1u64 << 52);
    let mut rounded = mantissa >> 29;
    let remainder = mantissa & ((1 << 29) - 1);
    if remainder > (1 << 28) || (remainder == 1 << 28 && rounded & 1 != 0) {
        rounded += 1;
    }
    let mut exponent = exp + 127;
    if rounded == 1 << 24 {
        rounded >>= 1;
        exponent += 1;
    }
    if exponent >= 255 {
        *flags |= 0x14;
        return sign | INF;
    }
    if remainder != 0 || lost {
        *flags |= 0x10;
    }
    sign | ((exponent as u32) << 23) | ((rounded as u32) & 0x7fffff)
}

// Arithmetic receives already unpacked values. f32 multiplication is exact
// in f64. When adding widely separated exponents, record a discarded nonzero
// operand even if it lies beyond the f64 significand.
fn arithmetic(a: u32, b: u32, multiply: bool, halve: bool, flags: &mut u32) -> u32 {
    if (a & !SIGN) > INF || (b & !SIGN) > INF {
        return NAN;
    }
    let (av, bv) = (f32::from_bits(a) as f64, f32::from_bits(b) as f64);
    let exact = if multiply { av * bv } else { av + bv };
    if exact.is_nan() {
        *flags |= 1;
        return NAN;
    }
    if exact.is_infinite() {
        return exact.is_sign_negative().then_some(SIGN).unwrap_or(0) | INF;
    }
    let lost = !multiply && ((exact - av) != bv || (exact - bv) != av);
    round(if halve { exact * 0.5 } else { exact }, lost, flags)
}

const fn recip_estimate(a: u32) -> u32 {
    (((1 << 19) / (2 * a + 1)) + 1) / 2
}
const fn rsqrt_estimate(mut a: u32) -> u32 {
    a = if a < 256 {
        a * 2 + 1
    } else {
        ((a >> 1) * 2 + 1) * 2
    };
    let mut b = 512;
    while (a as u64) * (b as u64 + 1) * (b as u64 + 1) < 1 << 28 {
        b += 1;
    }
    (b + 1) / 2
}
const fn rsqrt_table() -> [u32; 512] {
    let mut table = [0; 512];
    let mut a = 128;
    while a < 512 {
        table[a] = rsqrt_estimate(a as u32);
        a += 1;
    }
    table
}
const RSQRT: [u32; 512] = rsqrt_table();

fn estimate(input: u32, sqrt: bool, float: bool, flags: &mut u32) -> u32 {
    if !float {
        return if sqrt {
            if input < 0x40000000 {
                u32::MAX
            } else {
                RSQRT[(input >> 23) as usize] << 23
            }
        } else if input < 0x80000000 {
            u32::MAX
        } else {
            recip_estimate(input >> 23) << 23
        };
    }
    let bits = unpack(input, flags);
    let abs = bits & !SIGN;
    let sign = bits & SIGN;
    if abs > INF {
        return NAN;
    }
    if abs == 0 {
        *flags |= 2;
        return sign | INF;
    }
    if sqrt && sign != 0 {
        *flags |= 1;
        return NAN;
    }
    if abs == INF {
        return if sqrt { 0 } else { sign };
    }
    let exp = (abs >> 23) & 255;
    let fraction = abs & 0x7fffff;
    if sqrt {
        let scaled = if exp & 1 == 0 {
            256 | (fraction >> 15)
        } else {
            128 | (fraction >> 16)
        };
        ((380 - exp) / 2) << 23 | ((RSQRT[scaled as usize] & 255) << 15)
    } else {
        if exp >= 253 {
            *flags |= 8;
            return sign;
        }
        sign | ((253 - exp) << 23) | ((recip_estimate(256 | (fraction >> 15)) & 255) << 15)
    }
}

fn binary(a: u32, b: u32, kind: u32, flags: &mut u32) -> u32 {
    let a = unpack(a, flags);
    let b = unpack(b, flags);
    if a & !SIGN > INF || b & !SIGN > INF {
        return NAN;
    }
    match kind {
        0 => arithmetic(a, b, false, false, flags),        // add
        1 => arithmetic(a, b ^ SIGN, false, false, flags), // subtract
        2 => arithmetic(a, b, true, false, flags),
        3 | 4 => {
            // max/min propagate NaNs and distinguish signed zero.
            if a & !SIGN == 0 && b & !SIGN == 0 {
                return if kind == 3 { a & b } else { a | b };
            }
            if (f32::from_bits(a) > f32::from_bits(b)) == (kind == 3) {
                a
            } else {
                b
            }
        }
        5 => arithmetic(a, b ^ SIGN, false, false, flags) & !SIGN, // absolute difference
        6 | 7 => {
            let special =
                (a & !SIGN == INF && b & !SIGN == 0) || (a & !SIGN == 0 && b & !SIGN == INF);
            let product = if special {
                0
            } else {
                arithmetic(a, b, true, false, flags)
            };
            let product = unpack(product, flags);
            arithmetic(
                if kind == 6 { 0x40000000 } else { 0x40400000 },
                product ^ SIGN,
                false,
                kind == 7,
                flags,
            )
        }
        _ => unreachable!(),
    }
}

impl InterpreterCpu {
    pub(super) fn neon_float(&mut self, insn: u32, pc: u32, u: u32) -> Option<CpuState> {
        let rd = ((((insn >> 22) & 1) << 4) | ((insn >> 12) & 15)) as usize;
        let rn = ((((insn >> 7) & 1) << 4) | ((insn >> 16) & 15)) as usize;
        let rm = ((((insn >> 5) & 1) << 4) | (insn & 15)) as usize;
        let quad = insn & 0x40 != 0;
        let op = (insn >> 8) & 15;
        let bit4 = insn & 0x10 != 0;
        let bit21 = insn & 0x200000 != 0;
        let estimate_form = u == 1 && insn & 0x00bf0e10 == 0x00bb0400;
        let same_form = insn & 0x00900000 == 0 && matches!(op, 13 | 15);
        let (kind, pairwise) = if estimate_form {
            (0, false)
        } else if same_form {
            match (op, u, bit4, bit21) {
                (13, 0, false, false) => (0, false),
                (13, 0, false, true) => (1, false),
                (13, 1, true, false) => (2, false),
                (15, 0, false, false) => (3, false),
                (15, 0, false, true) => (4, false),
                (13, 1, false, false) => (0, true),
                (13, 1, false, true) => (5, false),
                (15, 1, false, false) => (3, true),
                (15, 1, false, true) => (4, true),
                (15, 0, true, false) => (6, false),
                (15, 0, true, true) => (7, false),
                _ => return None,
            }
        } else {
            return None;
        };
        if (pairwise && quad) || (quad && (rd | rm | if estimate_form { 0 } else { rn }) & 1 != 0) {
            return None;
        }
        let a = [
            self.get_dreg(rn),
            if quad { self.get_dreg(rn + 1) } else { 0 },
        ];
        let b = [
            self.get_dreg(rm),
            if quad { self.get_dreg(rm + 1) } else { 0 },
        ];
        let mut output = [0; 2];
        let mut flags = 0;
        for lane in 0..if quad { 4 } else { 2 } {
            let result = if estimate_form {
                estimate(
                    vector_lane(&b, lane, 32) as u32,
                    insn & 0x80 != 0,
                    insn & 0x100 != 0,
                    &mut flags,
                )
            } else {
                let (first, second) = if pairwise {
                    let source = if lane == 0 { &a } else { &b };
                    (vector_lane(source, 0, 32), vector_lane(source, 1, 32))
                } else {
                    (vector_lane(&a, lane, 32), vector_lane(&b, lane, 32))
                };
                binary(first as u32, second as u32, kind, &mut flags)
            };
            set_vector_lane(&mut output, lane, 32, result as u64);
        }
        self.set_dreg(rd, output[0]);
        if quad {
            self.set_dreg(rd + 1, output[1]);
        }
        self.fpscr |= flags;
        self.regs[15] = pc.wrapping_add(4);
        Some(CpuState::Normal)
    }
}
