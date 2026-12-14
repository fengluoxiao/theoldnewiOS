// Included in cf_preferences.rs. Use only the guest's own preferences tree.
use crate::frameworks::foundation::ns_user_defaults::domains;

fn preference_domain(env: &mut Environment, app_id: CFStringRef) -> id {
    if app_id == nil {
        return nil;
    }
    let app = ns_string::to_rust_string(env, app_id);
    if app == kCFPreferencesCurrentApplication || app == env.bundle.bundle_identifier() {
        nil
    } else if app == kCFPreferencesAnyApplication {
        ns_string::get_static_str(env, ".GlobalPreferences")
    } else {
        app_id
    }
}

fn CFPreferencesCopyAppValue(
    env: &mut Environment,
    key: CFStringRef,
    app_id: CFStringRef,
) -> CFPropertyListRef {
    let domain = preference_domain(env, app_id);
    let source: id = if domain == nil {
        msg_class![env; NSUserDefaults standardUserDefaults]
    } else {
        domains::dictionary(env, domain)
    };
    let value: id = msg![env; source objectForKey:key];
    msg![env; value copy]
}

fn CFPreferencesCopyValue(
    env: &mut Environment,
    key: CFStringRef,
    app_id: CFStringRef,
    _user: CFStringRef,
    _host: CFStringRef,
) -> CFPropertyListRef {
    let domain = preference_domain(env, app_id);
    let dict = domains::dictionary(env, domain);
    let value: id = msg![env; dict objectForKey:key];
    msg![env; value copy]
}

fn CFPreferencesSetAppValue(
    env: &mut Environment,
    key: CFStringRef,
    value: CFPropertyListRef,
    app_id: CFStringRef,
) {
    let domain = preference_domain(env, app_id);
    let dict = domains::dictionary(env, domain);
    domains::set(env, dict, key, value);
}

fn CFPreferencesSetValue(
    env: &mut Environment,
    key: CFStringRef,
    value: CFPropertyListRef,
    app_id: CFStringRef,
    _user: CFStringRef,
    _host: CFStringRef,
) {
    CFPreferencesSetAppValue(env, key, value, app_id);
}

fn CFPreferencesCopyKeyList(
    env: &mut Environment,
    app_id: CFStringRef,
    _user: CFStringRef,
    _host: CFStringRef,
) -> CFArrayRef {
    let domain = preference_domain(env, app_id);
    let dict = domains::dictionary(env, domain);
    let keys: id = msg![env; dict allKeys];
    let count: u32 = msg![env; keys count];
    if count == 0 {
        nil
    } else {
        msg![env; keys copy]
    }
}

fn CFPreferencesAppSynchronize(env: &mut Environment, app_id: CFStringRef) -> bool {
    let domain = preference_domain(env, app_id);
    domains::synchronize_domain(env, domain)
}

fn CFPreferencesSynchronize(
    env: &mut Environment,
    app_id: CFStringRef,
    _user: CFStringRef,
    _host: CFStringRef,
) -> bool {
    CFPreferencesAppSynchronize(env, app_id)
}
