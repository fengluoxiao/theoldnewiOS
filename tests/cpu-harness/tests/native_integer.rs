#[path = "../../../runtime/src/libc/math/oldnewios_integer.rs"]
mod arithmetic;
#[path = "../../../runtime/src/dyld/oldnewios_native_builtins.rs"]
mod routing;
#[test]
fn integer_arithmetic_matches_wide_independent_reference() {
    let signed = [
        i64::MIN,
        i64::MIN + 1,
        -12345678901234567,
        -4294967296,
        -65537,
        -1,
        0,
        1,
        65537,
        4294967296,
        12345678901234567,
        i64::MAX,
    ];
    for a in signed {
        for b in signed {
            let actual = arithmetic::signed64(a, b);
            let expected = if b == 0 {
                (0, 0)
            } else {
                (
                    (i128::from(a) / i128::from(b)) as i64,
                    (i128::from(a) % i128::from(b)) as i64,
                )
            };
            assert_eq!(actual, expected);
            let (a, b) = (a as i32, b as i32);
            let expected = if b == 0 {
                (0, 0)
            } else {
                (
                    (i64::from(a) / i64::from(b)) as i32,
                    (i64::from(a) % i64::from(b)) as i32,
                )
            };
            assert_eq!(arithmetic::signed32(a, b), expected);
        }
    }
    let unsigned = [
        0,
        1,
        2,
        0xffffffff,
        0x100000000,
        0x8000000000000000,
        u64::MAX,
    ];
    for a in unsigned {
        for b in unsigned {
            let expected = if b == 0 {
                (0, 0)
            } else {
                (
                    (u128::from(a) / u128::from(b)) as u64,
                    (u128::from(a) % u128::from(b)) as u64,
                )
            };
            assert_eq!(arithmetic::unsigned64(a, b), expected);
            let (a, b) = (a as u32, b as u32);
            let expected = if b == 0 {
                (0, 0)
            } else {
                (
                    (u64::from(a) / u64::from(b)) as u32,
                    (u64::from(a) % u64::from(b)) as u32,
                )
            };
            assert_eq!(arithmetic::unsigned32(a, b), expected);
        }
    }
}
#[test]
fn native_selection_is_limited_to_the_pure_runtime_family() {
    for symbol in [
        "___divsi3",
        "___udivsi3",
        "___modsi3",
        "___umodsi3",
        "___divdi3",
        "___udivdi3",
        "___moddi3",
        "___umoddi3",
        "___divmodsi4",
        "___udivmodsi4",
        "___divmoddi4",
        "___udivmoddi4",
    ] {
        assert!(routing::preferred("libgcc_s.1.dylib", symbol));
        assert!(routing::preferred("/usr/lib/libgcc_s.1.dylib", symbol));
        for application in [
            "AnyApplication",
            "Application.framework/Application",
            "libApplicationMath.dylib",
        ] {
            assert!(!routing::preferred(application, symbol));
        }
    }
    for symbol in [
        "___Unwind_SjLj_Register",
        "__Unwind_SjLj_Register",
        "___cxa_throw",
        "_malloc",
        "_memcpy",
        "___floatdidf",
    ] {
        assert!(!routing::preferred("libgcc_s.1.dylib", symbol));
    }
}
