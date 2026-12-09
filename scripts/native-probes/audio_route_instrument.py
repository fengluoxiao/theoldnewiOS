"""Observe legacy AudioSession results; never change status or output bytes."""


def instrument(runtime):
    path = runtime / 'src/frameworks/audio_toolbox/audio_session.rs'
    source = path.read_text(encoding='utf-8')
    for name in ['AudioSessionGetProperty', 'AudioSessionSetActive']:
        before = 'pub fn ' + name + '('
        assert source.count(before) == 1
        source = source.replace(before, 'fn ci_route_' + name + '_impl(')
    source += '''
fn ci_route_enabled() -> bool {
    use std::sync::{LazyLock, atomic::{AtomicU32, Ordering}};
    static ENABLED: LazyLock<bool> = LazyLock::new(|| std::env::var_os("OLDNEWIOS_AUDIO_ROUTE_TRACE").is_some());
    static COUNT: AtomicU32 = AtomicU32::new(0);
    *ENABLED && COUNT.fetch_add(1, Ordering::Relaxed) < 128
}
pub fn AudioSessionGetProperty(env: &mut Environment, property: AudioSessionPropertyID, size: MutPtr<u32>, out: MutVoidPtr) -> OSStatus {
    let trace = ci_route_enabled();
    let before = if trace && !size.is_null() { Some(env.mem.read(size)) } else { None };
    let result = ci_route_AudioSessionGetProperty_impl(env, property, size, out);
    if trace {
        let after = if !size.is_null() { Some(env.mem.read(size)) } else { None };
        let bytes = if result == 0 { env.mem.get_bytes_fallible(out.cast_const(), after.or(before).unwrap_or(0).min(16)) } else { None };
        eprintln!("[CI-AUDIO-ROUTE-GET] property={} status={result} capacity={before:?} size={after:?} bytes={bytes:02x?}", debug_fourcc(property));
    }
    result
}
pub fn AudioSessionSetActive(env: &mut Environment, active: u32) -> OSStatus {
    let trace = ci_route_enabled();
    let result = ci_route_AudioSessionSetActive_impl(env, active);
    if trace { eprintln!("[CI-AUDIO-ROUTE-ACTIVE] active={active} status={result}"); }
    result
}
'''
    path.write_text(source, encoding='utf-8', newline='\n')
