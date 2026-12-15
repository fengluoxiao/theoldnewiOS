/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Darwin ARM32 value layouts shared by the C and Objective-C bridges.
use crate::abi::GuestArg;
#[repr(C, packed)]
#[derive(Clone, Copy, Debug)]
pub struct CMTime { pub value: i64, pub timescale: i32, pub flags: u32, pub epoch: i64 }
unsafe impl crate::mem::SafeRead for CMTime {}
crate::abi::impl_GuestRet_for_large_struct!(CMTime);
impl GuestArg for CMTime {
    const REG_COUNT: usize = 6;
    fn from_regs(regs: &[u32]) -> Self {
        Self { value: i64::from_regs(&regs[..2]), timescale: regs[2] as i32,
               flags: regs[3], epoch: i64::from_regs(&regs[4..6]) }
    }
    fn to_regs(self, regs: &mut [u32]) {
        regs[..6].copy_from_slice(&[self.value as u32, (self.value >> 32) as u32,
            self.timescale as u32, self.flags, self.epoch as u32, (self.epoch >> 32) as u32]);
    }
}
#[repr(C, packed)]
#[derive(Clone, Copy, Debug)]
pub struct CMTimeRange { pub start: CMTime, pub duration: CMTime }
unsafe impl crate::mem::SafeRead for CMTimeRange {}
crate::abi::impl_GuestRet_for_large_struct!(CMTimeRange);
impl GuestArg for CMTimeRange {
    const REG_COUNT: usize = 12;
    fn from_regs(regs: &[u32]) -> Self {
        Self { start: CMTime::from_regs(&regs[..6]), duration: CMTime::from_regs(&regs[6..12]) }
    }
    fn to_regs(self, regs: &mut [u32]) {
        self.start.to_regs(&mut regs[..6]);self.duration.to_regs(&mut regs[6..12]);
    }
}
