//! Stateless integer arithmetic shared by Darwin compiler-rt helper exports.
//! Zero retains the existing HLE error result. Overflow never panics the host.
pub(crate) fn signed32(a: i32, b: i32) -> (i32, i32) {
    if b == 0 {
        (0, 0)
    } else {
        (a.wrapping_div(b), a.wrapping_rem(b))
    }
}
pub(crate) fn unsigned32(a: u32, b: u32) -> (u32, u32) {
    if b == 0 {
        (0, 0)
    } else {
        (a / b, a % b)
    }
}
pub(crate) fn signed64(a: i64, b: i64) -> (i64, i64) {
    if b == 0 {
        (0, 0)
    } else {
        (a.wrapping_div(b), a.wrapping_rem(b))
    }
}
pub(crate) fn unsigned64(a: u64, b: u64) -> (u64, u64) {
    if b == 0 {
        (0, 0)
    } else {
        (a / b, a % b)
    }
}
