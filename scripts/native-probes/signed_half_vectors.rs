//! Independent i128 arithmetic oracle for ARM/Thumb DSP halfword multiplies.
pub fn verify(
    mut execute: impl FnMut(u32, bool, [u32; 16], u32) -> (bool, [u32; 16], u32),
) -> usize {
    let values = [
        0, 1, 0xffffffff, 0x80008000, 0x7fff7fff, 0x00008000, 0x7fff8000, 0xabcd1234, 0x310e32e8,
    ];
    let signed = |v: u32, bits: u32| -> i128 {
        let v = i128::from(v) & ((1i128 << bits) - 1);
        if v & (1i128 << (bits - 1)) != 0 {
            v - (1i128 << bits)
        } else {
            v
        }
    };
    let mut count = 0;
    for operation in 0..5 {
        for top_n in [false, true] {
            for top_m in [false, true] {
                if (operation == 2 || operation == 3) && top_n {
                    continue;
                }
                for (rd, ra, rn, rm) in [
                    (3, 2, 4, 9),
                    (4, 2, 4, 9),
                    (9, 2, 4, 9),
                    (2, 2, 4, 9),
                    (9, 4, 4, 9),
                ] {
                    if operation == 4 && rd == ra {
                        continue;
                    }
                    for (i, &n) in values.iter().enumerate() {
                        for &m in &values {
                            for sticky in [false, true] {
                                for thumb in [false, true] {
                                    let mut initial = [0x5a1122a5u32; 16];
                                    initial[ra] = values[(i + 3) % values.len()];
                                    initial[rn] = n;
                                    initial[rm] = m;
                                    initial[15] = 0x1000;
                                    let flags = 0xa00f0010
                                        | if sticky { 1 << 27 } else { 0 }
                                        | if thumb { 32 } else { 0 };
                                    let acc = operation == 0 || operation == 2;
                                    let word = if thumb {
                                        let base = match operation {
                                            0 | 1 => 0xfb100000,
                                            2 | 3 => 0xfb300000,
                                            _ => 0xfbc00080,
                                        };
                                        base | (rn as u32) << 16
                                            | (if acc || operation == 4 { ra as u32 } else { 15 })
                                                << 12
                                            | (rd as u32) << 8
                                            | (u32::from(top_n) << 5)
                                            | (u32::from(top_m) << 4)
                                            | rm as u32
                                    } else {
                                        let base = match operation {
                                            0 => 0xe1000080,
                                            1 => 0xe1600080,
                                            2 => 0xe1200080,
                                            3 => 0xe12000a0,
                                            _ => 0xe1400080,
                                        };
                                        base | (rd as u32) << 16
                                            | (if acc || operation == 4 { ra as u32 } else { 0 })
                                                << 12
                                            | (rm as u32) << 8
                                            | (u32::from(top_n) << 5)
                                            | (u32::from(top_m) << 6)
                                            | rn as u32
                                    };
                                    let a = if operation == 2 || operation == 3 {
                                        signed(initial[rn], 32)
                                    } else {
                                        signed(initial[rn] >> if top_n { 16 } else { 0 }, 16)
                                    };
                                    let b = signed(initial[rm] >> if top_m { 16 } else { 0 }, 16);
                                    let product = if operation == 2 || operation == 3 {
                                        (a * b).div_euclid(65536)
                                    } else {
                                        a * b
                                    };
                                    let mut expected = initial;
                                    let mut expected_flags = flags;
                                    if operation == 4 {
                                        let result = i128::from(
                                            (u64::from(initial[rd]) << 32) | u64::from(initial[ra]),
                                        ) + product;
                                        expected[ra] = result as u32;
                                        expected[rd] = (result >> 32) as u32;
                                    } else {
                                        let result =
                                            product + if acc { signed(initial[ra], 32) } else { 0 };
                                        expected[rd] = result as u32;
                                        if acc && !(-2147483648..=2147483647).contains(&result) {
                                            expected_flags |= 1 << 27;
                                        }
                                    }
                                    expected[15] += 4;
                                    let (normal, actual, actual_flags) =
                                        execute(word, thumb, initial, flags);
                                    assert!(normal, "{word:08x}");
                                    assert_eq!(
                                        actual, expected,
                                        "{word:08x} thumb={thumb} input={initial:08x?}"
                                    );
                                    assert_eq!(actual_flags, expected_flags, "flags {word:08x}");
                                    count += 1;
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    // Observed A32 SMLABB with Rd==Rm must retain the distinct accumulator.
    let mut initial = [0u32; 16];
    initial[4] = 0xffffffff;
    initial[9] = 11;
    initial[2] = 0x310e32e8;
    initial[15] = 0x1000;
    let (normal, actual, flags) = execute(0xe1042984, false, initial, 0x10);
    assert!(normal);
    assert_eq!(actual[4], 0x310e32dd);
    assert_eq!(flags, 0x10);
    for (word, thumb) in [
        (0xe10f2984, false),
        (0xe1632984, false),
        (0xe12329a4, false),
        (0xe1422984, false),
        (0xfb142f09, true),
        (0xfbc42289, true),
        (0xfb1d2309, true),
    ] {
        let (normal, actual, flags) =
            execute(word, thumb, initial, 0x10 | if thumb { 32 } else { 0 });
        assert!(!normal, "reserved DSP operands fell through: {word:08x}");
        let mut expected = initial;
        expected[15] += 4;
        assert_eq!(actual, expected);
        assert_eq!(flags, 0x10 | if thumb { 32 } else { 0 });
    }
    // A failed A32 condition skips even an otherwise invalid operand list.
    let (normal, actual, flags) = execute(0x010f2984, false, initial, 0x10);
    let mut skipped = initial;
    skipped[15] += 4;
    assert!(normal);
    assert_eq!(actual, skipped);
    assert_eq!(flags, 0x10);
    count + 1
}
