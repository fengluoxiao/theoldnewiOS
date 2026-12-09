//! Check actual guest libm export arguments and return registers on iOS27.
use crate::{
    cpu::Cpu,
    mem::{MutPtr, Ptr},
    Environment,
};
fn call(env: &mut Environment, name: &str, words: &[u32]) -> [u32; 2] {
    let function = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, name)
        .unwrap();
    let sp = env.cpu.regs()[Cpu::SP];
    let stack = sp - 64;
    for (i, &word) in words.iter().enumerate() {
        if i < 4 {
            env.cpu.regs_mut()[i] = word;
        } else {
            let p: MutPtr<u32> = Ptr::from_bits(stack + (i as u32 - 4) * 4);
            env.mem.write(p, word);
        }
    }
    env.cpu.regs_mut()[Cpu::SP] = stack;
    function.call_without_pushing_stack_frame(env);
    let result = [env.cpu.regs()[0], env.cpu.regs()[1]];
    env.cpu.regs_mut()[Cpu::SP] = sp;
    result
}
fn double(x: f64) -> [u32; 2] {
    let b = x.to_bits();
    [b as u32, (b >> 32) as u32]
}
fn as_double(words: [u32; 2]) -> f64 {
    f64::from_bits(u64::from(words[0]) | (u64::from(words[1]) << 32))
}
fn as_integer(words: [u32; 2]) -> i64 {
    (u64::from(words[0]) | (u64::from(words[1]) << 32)) as i64
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    for (x, y, want) in [(3.0f32, 4.0f32, 5.0f32), (-3.0, 4.0, 5.0), (0.0, -0.0, 0.0)] {
        let result = call(
            env,
            "_hypotf",
            &[x.to_bits(), y.to_bits(), 0x7fc00001, 0x7fc00002],
        );
        assert_eq!(
            f32::from_bits(result[0]),
            want,
            "hypotf uses two 32-bit floats"
        );
    }
    let result = call(
        env,
        "_hypotf",
        &[f32::INFINITY.to_bits(), f32::NAN.to_bits(), 0, 0],
    );
    assert_eq!(f32::from_bits(result[0]), f32::INFINITY);
    let x = double(3.0e200);
    let y = double(4.0e200);
    let result = as_double(call(env, "_hypot", &[x[0], x[1], y[0], y[1]]));
    assert!(
        (result / 5.0e200 - 1.0).abs() < 1e-14,
        "hypot avoids intermediate square overflow"
    );
    let old_round = call(env, "_fegetround", &[])[0];
    assert_eq!(call(env, "_fesetround", &[0])[0], 0);
    for (x, want) in [
        (2.5, 2.0),
        (3.5, 4.0),
        (-2.5, -2.0),
        (-3.5, -4.0),
        (-0.0, -0.0),
    ] {
        for name in ["_rintf", "_nearbyintf"] {
            let got = f32::from_bits(call(env, name, &[(x as f32).to_bits(), 0xdeadbeef])[0]);
            assert_eq!(got.to_bits(), (want as f32).to_bits());
        }
        let got = as_double(call(env, "_nearbyint", &double(x)));
        assert_eq!(got.to_bits(), (want as f64).to_bits());
    }
    assert_eq!(call(env, "_fesetround", &[0xc00000])[0], 0);
    for name in ["_rintf", "_nearbyintf"] {
        assert_eq!(
            f32::from_bits(call(env, name, &[(-3.75f32).to_bits()])[0]),
            -3.0
        );
    }
    for (x, want) in [(5.5, 6), (-5.5, -6), (1099511627776.5, 1099511627777)] {
        for name in ["_llround", "_llroundl"] {
            assert_eq!(
                as_integer(call(env, name, &double(x))),
                want,
                "64-bit integer result in r0/r1"
            );
        }
    }
    assert_eq!(
        as_integer(call(env, "_llroundf", &[(-5.5f32).to_bits(), 0xdeadbeef])),
        -6
    );
    call(env, "_fesetround", &[old_round]);
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-SCALAR-MATH-TEST] native iOS27 float/double hypot ABI, infinity and large operands, signed/tie rounding modes and 64-bit llround family results passed");
}
