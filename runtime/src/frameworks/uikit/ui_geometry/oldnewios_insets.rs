/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! One ARM32 layout for inset arguments and 16-byte indirect returns.
use crate::{
    abi::{impl_GuestRet_for_large_struct, GuestArg},
    frameworks::core_graphics::CGFloat,
    mem::SafeRead,
    Environment,
};
#[derive(Copy, Clone, Debug, Default, PartialEq)]
#[repr(C, packed)]
pub struct UIEdgeInsets {
    pub top: CGFloat,
    pub left: CGFloat,
    pub bottom: CGFloat,
    pub right: CGFloat,
}
unsafe impl SafeRead for UIEdgeInsets {}
impl_GuestRet_for_large_struct!(UIEdgeInsets);
impl GuestArg for UIEdgeInsets {
    const REG_COUNT: usize = 4;
    fn from_regs(regs: &[u32]) -> Self {
        Self { top: f32::from_bits(regs[0]), left: f32::from_bits(regs[1]),
            bottom: f32::from_bits(regs[2]), right: f32::from_bits(regs[3]) }
    }
    fn to_regs(self, regs: &mut [u32]) {
        regs[..4].copy_from_slice(&[self.top.to_bits(), self.left.to_bits(),
            self.bottom.to_bits(), self.right.to_bits()]);
    }
}
pub(crate) fn UIEdgeInsetsMakeWithEdges(_: &mut Environment, edges: u32, value: CGFloat) -> UIEdgeInsets {
    UIEdgeInsets {
        top: if edges & 1 != 0 { value } else { 0.0 },
        left: if edges & 2 != 0 { value } else { 0.0 },
        bottom: if edges & 4 != 0 { value } else { 0.0 },
        right: if edges & 8 != 0 { value } else { 0.0 },
    }
}
