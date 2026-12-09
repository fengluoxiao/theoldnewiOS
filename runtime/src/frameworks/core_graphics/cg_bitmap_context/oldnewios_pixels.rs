/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. https://mozilla.org/MPL/2.0/. */
//! Packed Quartz bitmap layout, shared by drawing and image snapshots.
#[derive(Clone, Copy, Debug)]
pub enum Layout {
    Bytes {
        size: usize,
        r: usize,
        g: usize,
        b: usize,
        a: Option<usize>,
    },
    Rgb555 {
        little: bool,
    },
}
impl Default for Layout {
    fn default() -> Self {
        Self::Bytes {
            size: 4,
            r: 0,
            g: 1,
            b: 2,
            a: Some(3),
        }
    }
}
impl Layout {
    pub fn parse(gray: bool, bits: u32, info: u32) -> Option<Self> {
        let alpha = info & 31;
        let order = info & 0x7000;
        if info & !(31 | 0x7000) != 0 {
            return None;
        }
        if !gray && bits == 5 && alpha == 6 && matches!(order, 0 | 0x1000 | 0x3000) {
            return Some(Self::Rgb555 {
                little: order == 0x1000,
            });
        }
        if bits != 8 {
            return None;
        }
        let (size, r, g, b, a) = if gray {
            if !matches!(order, 0 | 0x4000) {
                return None;
            }
            match alpha {
                0 => (1, 0, 0, 0, None),
                1 | 3 => (2, 0, 0, 0, Some(1)),
                2 | 4 => (2, 1, 1, 1, Some(0)),
                5 => (2, 0, 0, 0, None),
                6 => (2, 1, 1, 1, None),
                7 => (1, 0, 0, 0, Some(0)),
                _ => return None,
            }
        } else {
            match alpha {
                0 => (3, 0, 1, 2, None),
                1 | 3 => (4, 0, 1, 2, Some(3)),
                2 | 4 => (4, 1, 2, 3, Some(0)),
                5 => (4, 0, 1, 2, None),
                6 => (4, 1, 2, 3, None),
                7 => (1, 0, 0, 0, Some(0)),
                _ => return None,
            }
        };
        let little = order == 0x2000;
        if !matches!(order, 0 | 0x4000) && !(size == 4 && little) {
            return None;
        }
        let offset = |n| if little { size - 1 - n } else { n };
        Some(Self::Bytes {
            size,
            r: offset(r),
            g: offset(g),
            b: offset(b),
            a: a.map(offset),
        })
    }
    pub fn size(self) -> usize {
        match self {
            Self::Bytes { size, .. } => size,
            Self::Rgb555 { .. } => 2,
        }
    }
    pub fn read(self, data: &[u8]) -> Option<[u8; 4]> {
        if data.len() < self.size() {
            return None;
        }
        Some(match self {
            Self::Bytes { r, g, b, a, .. } => {
                [data[r], data[g], data[b], a.map_or(255, |a| data[a])]
            }
            Self::Rgb555 { little } => {
                let bytes = [data[0], data[1]];
                let word = if little {
                    u16::from_le_bytes(bytes)
                } else {
                    u16::from_be_bytes(bytes)
                };
                let expand = |n: u16| {
                    let n = n & 31;
                    ((n << 3) | (n >> 2)) as u8
                };
                [expand(word >> 10), expand(word >> 5), expand(word), 255]
            }
        })
    }
    pub fn write(self, data: &mut [u8], rgba: [u8; 4], alpha_only: bool) -> bool {
        if data.len() < self.size() {
            return false;
        }
        match self {
            Self::Bytes { r, g, b, a, .. } => {
                if !alpha_only {
                    data[r] = rgba[0];
                    data[g] = rgba[1];
                    data[b] = rgba[2];
                }
                if let Some(a) = a {
                    data[a] = rgba[3];
                }
            }
            Self::Rgb555 { little } => {
                let quantize = |v: u8| (v as u16 * 31 + 127) / 255;
                let word = (quantize(rgba[0]) << 10) | (quantize(rgba[1]) << 5) | quantize(rgba[2]);
                let bytes = if little {
                    word.to_le_bytes()
                } else {
                    word.to_be_bytes()
                };
                data[..2].copy_from_slice(&bytes);
            }
        }
        true
    }
}
