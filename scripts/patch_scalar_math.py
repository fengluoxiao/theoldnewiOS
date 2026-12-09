"""Correct scalar libm types and rounding families shared by ARM32 callers."""


def apply(root, replace_once):
    path = root / 'src/libc/math.rs'
    source = path.read_text(encoding='utf-8')

    def body(name, replacement):
        nonlocal source
        start = source.index('fn '+name+'(')
        end = source.index('\n}', start) + 2
        source = source[:start] + replacement + source[end:]

    body('hypot', '''fn hypot(_env: &mut Environment, x: f64, y: f64) -> f64 {
    x.hypot(y)
}''')
    body('hypotf', '''fn hypotf(_env: &mut Environment, x: f32, y: f32) -> f32 {
    // Both ARM32 arguments occupy ONE core register, as does the result.
    x.hypot(y)
}''')
    body('nearbyintf', '''fn nearbyintf(env: &mut Environment, x: f32) -> f32 {
    rint(env, f64::from(x)) as f32
}''')
    body('nearbyint', '''fn nearbyint(env: &mut Environment, x: f64) -> f64 {
    rint(env, x)
}''')
    body('rintf', '''fn rintf(env: &mut Environment, x: f32) -> f32 {
    rint(env, f64::from(x)) as f32
}''')
    body('llroundf', '''fn llroundf(_env: &mut Environment, x: f32) -> i64 {
    unsafe { native_llroundf(x) }
}''')
    body('llround', '''fn llround(_env: &mut Environment, x: f64) -> i64 {
    unsafe { native_llround(x) }
}''')
    source += '''
// Resolve native libSystem/libm directly. Guest dyld exports are separate
// Rust thunks; this never calls the emulated function recursively.
unsafe extern "C" {
    #[link_name = "llround"] fn native_llround(x: f64) -> i64;
    #[link_name = "llroundf"] fn native_llroundf(x: f32) -> i64;
}
fn llroundl(env: &mut Environment, x: f64) -> i64 {
    // Darwin ARM32 long double uses the same 64-bit format as double.
    llround(env, x)
}
'''
    source = source.replace('    export_c_func!(llround(_)),',
                            '    export_c_func!(llround(_)),\n    export_c_func!(llroundl(_)),')
    path.write_text(source, encoding='utf-8', newline='\n')
