"""Keep one ProcessInfo OS version string consistent with its version fields."""
def apply(root,replace_once):
    replace_once(root/'src/frameworks/foundation/ns_process_info.rs','''- (id)operatingSystemVersionString {
    assert_process_info_singleton(env, this); // TODO
    // Human-readable only. Puzzle Agent uses this together with
    // operatingSystemName while collecting platform diagnostics.
    ns_string::get_static_str(env, "Version 3.1.3 (Build 7E18)")
}''','')
