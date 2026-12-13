"""Decode ARM32 Objective-C BOOL/C bool from its 8-bit argument value."""

def apply(root, replace_once):
    path = root / 'src/abi.rs'
    replace_once(path, '''impl GuestArg for bool {
    const REG_COUNT: usize = 1;
    fn from_regs(regs: &[u32]) -> Self {
        <u32 as GuestArg>::from_regs(regs) != 0
''', '''impl GuestArg for bool {
    const REG_COUNT: usize = 1;
    fn from_regs(regs: &[u32]) -> Self {
        // Only the low byte belongs to BOOL. Register bits above it may
        // contain an earlier value and must not turn false into true.
        (<u32 as GuestArg>::from_regs(regs) as u8) != 0
''')
