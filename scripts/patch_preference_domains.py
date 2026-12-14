"""Use one sandboxed preference store for Foundation and CoreFoundation."""


def apply(root, replace_once):
    ns = root / 'src/frameworks/foundation/ns_user_defaults.rs'
    cf = root / 'src/frameworks/core_foundation/cf_preferences.rs'

    def method(signature, body):
        text = ns.read_text(encoding='utf-8')
        start = text.index(signature)
        opening = text.index('{', start)
        end = text.index('\n}', opening)
        replace_once(ns, text[start:end], text[start:opening+1] + '\n    ' + body)

    replace_once(ns, '    standard_defaults: Option<id>,', '''    standard_defaults: Option<id>,
    domains: domains::Store,''')
    replace_once(ns, '    app_domain_dict: id,', '''    app_domain_dict: id,
    suites: Vec<String>,''')
    replace_once(ns, '        app_domain_dict: nil,', '''        app_domain_dict: nil,
        suites: Vec::new(),''')
    replace_once(ns, 'pub const CLASSES: ClassExports = objc_classes! {',
                 'pub(crate) mod domains;\n\npub const CLASSES: ClassExports = objc_classes! {')
    method('- (id)initWithSuiteName:', 'domains::initialize(env, this, _suite_name)')
    method('- (id)init {', 'domains::initialize(env, this, nil)')
    method('- (())addSuiteNamed:', 'domains::search_suite(env, this, _suite_name, true);')
    method('- (())removeSuiteNamed:', 'domains::search_suite(env, this, _suite_name, false);')
    method('- (())setPersistentDomain:', 'domains::replace(env, domain_name, domain);')
    method('- (())removePersistentDomainForName:', 'domains::replace(env, _domain_name, nil);')
    method('- (id)persistentDomainForName:', 'domains::snapshot(env, _domain_name)')
    method('- (())setValue:(id)val forKey:', '() = msg![env; this setObject:val forKey:key];')
    method('- (())setObject:(id)object forKey:', '''let dict = env.objc.borrow::<NSUserDefaultsHostObject>(this).app_domain_dict;
    domains::set(env, dict, key, object);''')
    method('- (())removeObjectForKey:', '''let dict = env.objc.borrow::<NSUserDefaultsHostObject>(this).app_domain_dict;
    domains::set(env, dict, key, nil);''')
    method('- (bool)synchronize {', 'domains::synchronize(env)')
    replace_once(ns, '    let res = msg![env; global_domain_dict objectForKey:key];',
                 '''    for suite in domains::search_list(env, this) {
        let value: id = msg![env; suite objectForKey:key];
        if value != nil { return value; }
    }
    let res = msg![env; global_domain_dict objectForKey:key];''')
    replace_once(ns, '    () = msg![env; dict addEntriesFromDictionary:global_domain_dict];',
                 '''    () = msg![env; dict addEntriesFromDictionary:global_domain_dict];
    for suite in domains::search_list(env, this).into_iter().rev() {
        () = msg![env; dict addEntriesFromDictionary:suite];
    }''')

    text = cf.read_text(encoding='utf-8')
    start = text.index('type CFPropertyListRef = CFTypeRef;') + len('type CFPropertyListRef = CFTypeRef;')
    end = text.index('pub const kCFPreferencesCurrentApplication:', start)
    replace_once(cf, text[start:end], '\n\ninclude!("preference_domains.rs");\n\n')
    replace_once(cf, '    export_c_func!(CFPreferencesCopyAppValue(_, _)),',
                 '''    export_c_func!(CFPreferencesCopyAppValue(_, _)),
    export_c_func!(CFPreferencesCopyValue(_, _, _, _)),''')
