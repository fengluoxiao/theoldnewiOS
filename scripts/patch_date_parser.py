"""Use the host's Unicode date parser for the guest NSDateFormatter."""


def apply(root, replace_once):
    replace_once(root / 'build.rs', '"http_session", "javascript_core"] {',
                 '"http_session", "javascript_core", "date_parser"] {')
    path = root / 'src/frameworks/foundation/ns_date_formatter.rs'
    before = 'pub const CLASSES: ClassExports = objc_classes! {'
    replace_once(path, before, '#[cfg(target_os = "ios")]\nmod native_parser;\n\n' + before)
    source = path.read_text(encoding='utf-8')
    start = source.index('    let s = ns_string::to_rust_string(env, string).into_owned();',
                         source.index('- (id)dateFromString:'))
    end = source.index('\n}\n', start)
    previous = source[start:end]
    replace_once(path, previous, '''    #[cfg(target_os = "ios")]
    {
        match native_parser::parse(env, this, string) {
            Some(time) => msg_class![env; NSDate dateWithTimeIntervalSinceReferenceDate:time],
            None => nil,
        }
    }
    #[cfg(not(target_os = "ios"))]
    {
''' + previous + '\n    }')
