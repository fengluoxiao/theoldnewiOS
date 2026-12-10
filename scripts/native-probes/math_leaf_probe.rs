//! Verify exported scalar math fast and ordinary calls against actual iOS libm.
use crate::{abi::CallFromHost, libc::errno::__error, Environment};
extern "C" {
    fn oldnewios_ci_native_math_leaf(operation: u32, bits: u64, error: *mut i32) -> u64;
}
pub fn run(env: &mut Environment) {
    let saved_regs = *env.cpu.regs();
    let saved_cpsr = env.cpu.cpsr();
    let errno = __error(env);
    let saved_errno = env.mem.read(errno);
    let count = env.cpu.fast_math_calls();
    for (index, symbol) in [
        "_floorf", "_ceilf", "_truncf", "_roundf", "_floor", "_ceil", "_trunc", "_round",
    ]
    .into_iter()
    .enumerate()
    {
        let function = env
            .dyld
            .create_proc_address(&mut env.mem, &mut env.cpu, symbol)
            .unwrap();
        for value in [
            0.0f64,
            -0.0,
            1.5,
            -1.5,
            0.25,
            -0.25,
            1.0e-40,
            -1.0e-40,
            f64::from_bits(1),
            -f64::from_bits(1),
            16777215.5,
            1.0e100,
            -1.0e100,
            f64::INFINITY,
            f64::NEG_INFINITY,
            f64::NAN,
        ] {
            let bits = if index < 4 {
                u64::from((value as f32).to_bits())
            } else {
                value.to_bits()
            };
            let mut native_errno = 0;
            let expected =
                unsafe { oldnewios_ci_native_math_leaf(index as u32, bits, &mut native_errno) };
            assert_eq!(native_errno, 73, "native rounding preserves errno");
            for enabled in [false, true] {
                env.cpu.set_fast_tsd_enabled(enabled);
                env.mem.write(errno, 73i32);
                if index < 4 {
                    let result: f32 = function.call_from_host(env, (f32::from_bits(bits as u32),));
                    let expected = f32::from_bits(expected as u32);
                    assert!(
                        result.to_bits() == expected.to_bits()
                            || (result.is_nan() && expected.is_nan()),
                        "{symbol} {value} enabled={enabled}"
                    );
                } else {
                    let result: f64 = function.call_from_host(env, (f64::from_bits(bits),));
                    let expected = f64::from_bits(expected);
                    assert!(
                        result.to_bits() == expected.to_bits()
                            || (result.is_nan() && expected.is_nan()),
                        "{symbol} {value} enabled={enabled}"
                    );
                }
                assert_eq!(env.mem.read(errno), 73);
            }
        }
    }
    assert!(
        env.cpu.fast_math_calls() > count,
        "actual guest host imports took the scalar path"
    );
    env.cpu.set_fast_tsd_enabled(true);
    env.mem.write(errno, saved_errno);
    env.cpu.regs_mut().copy_from_slice(&saved_regs);
    env.cpu.set_cpsr(saved_cpsr);
    eprintln!("[CI-MATH-LEAF-TEST] actual iOS27 libm matches fast and ordinary ARM32 float/double floor/ceil/trunc/round, signed zero, infinities, NaNs and errno preservation passed");
}
