//! Real native iOS cookie semantics, with no external network dependency.
use crate::{
    frameworks::foundation::{ns_string, NSUInteger},
    objc::{id, msg, msg_class, nil, release},
    Environment,
};
fn text(env: &mut Environment, value: &'static str) -> id {
    ns_string::get_static_str(env, value)
}
fn url(env: &mut Environment, value: &'static str) -> id {
    let value = text(env, value);
    msg_class![env;NSURL URLWithString:value]
}
fn put(env: &mut Environment, dict: id, key: &'static str, value: &'static str) {
    let key = text(env, key);
    let value = text(env, value);
    () = msg![env;dict setObject:value forKey:key];
}
fn count(env: &mut Environment, array: id) -> NSUInteger {
    msg![env;array count]
}
fn check_cookies(env: &mut Environment, array: id, expected: &[(&str, &str)]) {
    let mut values = Vec::new();
    for i in 0..count(env, array) {
        let cookie: id = msg![env;array objectAtIndex:i];
        let name: id = msg![env;cookie name];
        let value: id = msg![env;cookie value];
        values.push((
            ns_string::to_rust_string(env, name).into_owned(),
            ns_string::to_rust_string(env, value).into_owned(),
        ));
    }
    values.sort();
    let mut expected = expected.to_vec();
    expected.sort();
    assert_eq!(
        values
            .iter()
            .map(|(k, v)| (k.as_str(), v.as_str()))
            .collect::<Vec<_>>(),
        expected
    );
}
pub(crate) fn run(env: &mut Environment) {
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let properties: id = msg_class![env;NSMutableDictionary dictionary];
    put(env, properties, "Name", "bridge");
    put(env, properties, "Value", "original");
    put(env, properties, "Domain", "cookie.example.invalid");
    put(env, properties, "Path", "/music");
    put(env, properties, "Secure", "TRUE");
    let origin = url(env, "https://cookie.example.invalid/music/index");
    let key = text(env, "OriginURL");
    () = msg![env;properties setObject:origin forKey:key];
    let cookie: id = msg_class![env;NSHTTPCookie cookieWithProperties:properties];
    assert_ne!(cookie, nil);
    let name: id = msg![env;cookie name];
    assert_eq!(ns_string::to_rust_string(env, name), "bridge");
    let secure: bool = msg![env;cookie isSecure];
    assert!(secure);
    // Invalid cookies must stay invalid rather than generating fake objects.
    let empty: id = msg_class![env;NSDictionary dictionary];
    let invalid: id = msg_class![env;NSHTTPCookie cookieWithProperties:empty];
    assert_eq!(invalid, nil);
    let cookies: id = msg_class![env;NSArray arrayWithObject:cookie];
    let fields: id = msg_class![env;NSHTTPCookie requestHeaderFieldsWithCookies:cookies];
    let key = text(env, "Cookie");
    let header: id = msg![env;fields objectForKey:key];
    assert!(ns_string::to_rust_string(env, header).contains("bridge=original"));
    let storage: id = msg_class![env;NSHTTPCookieStorage sharedHTTPCookieStorage];
    () = msg![env;storage setCookieAcceptPolicy:0i32];
    () = msg![env;storage setCookie:cookie];
    let found: id = msg![env;storage cookiesForURL:origin];
    assert_eq!(count(env, found), 1);
    for target in [
        "http://cookie.example.invalid/music/index",
        "https://cookie.example.invalid/other",
        "https://other.example.invalid/music/index",
    ] {
        let target = url(env, target);
        let found: id = msg![env;storage cookiesForURL:target];
        assert_eq!(count(env, found), 0);
    }
    put(env, properties, "Value", "replacement");
    let replacement: id = msg_class![env;NSHTTPCookie cookieWithProperties:properties];
    () = msg![env;storage setCookie:replacement];
    let found: id = msg![env;storage cookiesForURL:origin];
    assert_eq!(count(env, found), 1);
    let stored: id = msg![env;found objectAtIndex:0u32];
    let value: id = msg![env;stored value];
    assert_eq!(ns_string::to_rust_string(env, value), "replacement");
    () = msg![env;storage deleteCookie:replacement];
    let found: id = msg![env;storage cookiesForURL:origin];
    assert_eq!(count(env, found), 0);
    let headers: id = msg_class![env;NSMutableDictionary dictionary];
    put(
        env,
        headers,
        "Set-Cookie",
        "parsed=yes; Path=/; Secure; HttpOnly; Max-Age=3600",
    );
    let parsed: id =
        msg_class![env;NSHTTPCookie cookiesWithResponseHeaderFields:headers forURL:origin];
    assert_eq!(count(env, parsed), 1);
    let parsed_cookie: id = msg![env;parsed objectAtIndex:0u32];
    let http_only: bool = msg![env;parsed_cookie isHTTPOnly];
    assert!(http_only);
    () = msg![env;storage setCookieAcceptPolicy:1i32];
    let policy: i32 = msg![env;storage cookieAcceptPolicy];
    assert_eq!(policy, 1);
    () = msg![env;storage setCookie:parsed_cookie];
    let found: id = msg![env;storage cookiesForURL:origin];
    // Native iOS permits this explicit insertion even when automatic response
    // acceptance is disabled. Preserve the host contract rather than treating
    // the automatic-accept policy as a ban on the explicit setter.
    assert_eq!(count(env, found), 1);
    () = msg![env;storage setCookieAcceptPolicy:0i32];
    () = msg![env;storage setCookies:parsed forURL:origin mainDocumentURL:origin];
    let found: id = msg![env;storage cookiesForURL:origin];
    assert_eq!(count(env, found), 1);
    () = msg![env;storage deleteCookie:parsed_cookie];
    verify_store_storage(env, storage, origin, cookie);
    verify_date_and_domain(env, storage);
    () = msg![env;pool drain];
    eprintln!("[CI-HTTP-COOKIE-TEST] native iOS27 validation, URL properties, response parsing, secure/domain/path matching, replacement, deletion and accept policy passed");
}

fn verify_store_storage(env: &mut Environment, foundation: id, origin: id, cookie: id) {
    let store: id = msg_class![env;SSVCookieStorage sharedStorage];
    let alias: id = msg_class![env;SSVCookieStorage sharedInstance];
    assert_ne!(store, nil);
    assert_eq!(store, alias);
    let empty: id = msg![env;store cookieHeadersForURL:origin userIdentifier:nil];
    assert_eq!(empty, nil);
    let values: id = msg_class![env;NSArray arrayWithObject:cookie];
    () = msg![env;store setCookies:values forUserIdentifier:nil];
    let found: id = msg![env;foundation cookiesForURL:origin];
    assert_eq!(count(env, found), 1);
    let headers: id = msg![env;store cookieHeadersForURL:origin userIdentifier:nil];
    let key = text(env, "Cookie");
    let header: id = msg![env;headers objectForKey:key];
    assert!(ns_string::to_rust_string(env, header).contains("bridge=original"));
    let insecure = url(env, "http://cookie.example.invalid/music/index");
    let found: id = msg![env;store cookiesForURL:insecure userIdentifier:nil];
    assert_eq!(count(env, found), 0);
    let one: id = msg_class![env;NSNumber numberWithInt:123i32];
    let two: id = msg_class![env;NSNumber numberWithInt:456i32];
    let properties: id = msg_class![env;NSMutableDictionary dictionary];
    for (key, value) in [
        ("Name", "partition"),
        ("Value", "account-one"),
        ("Domain", "cookie.example.invalid"),
        ("Path", "/"),
        ("Secure", "TRUE"),
    ] {
        put(env, properties, key, value);
    }
    let account: id = msg_class![env;NSHTTPCookie cookieWithProperties:properties];
    let values: id = msg_class![env;NSArray arrayWithObject:account];
    () = msg![env;store setCookies:values forUserIdentifier:one];
    let found: id = msg![env;store cookiesForURL:origin userIdentifier:one];
    check_cookies(
        env,
        found,
        &[("bridge", "original"), ("partition", "account-one")],
    );
    let all: id = msg![env;store allCookiesForUserIdentifier:one];
    check_cookies(env, all, &[("partition", "account-one")]);
    let found: id = msg![env;store cookiesForURL:origin userIdentifier:two];
    check_cookies(env, found, &[("bridge", "original")]);
    let found: id = msg![env;foundation cookiesForURL:origin];
    assert_eq!(
        count(env, found),
        1,
        "account cookie leaked into ordinary NSURLSession jar"
    );
    let fields: id = msg_class![env;NSMutableDictionary dictionary];
    put(
        env,
        fields,
        "X-Apple-Set-User-Cookie",
        "account=user; Path=/; Secure",
    );
    put(
        env,
        fields,
        "X-Apple-Set-Cookie",
        "global=shared; Path=/; Secure",
    );
    let response: id = msg_class![env;NSHTTPURLResponse alloc];
    let version = text(env, "HTTP/1.1");
    let response: id = msg![env;response initWithURL:origin statusCode:200i32 HTTPVersion:version headerFields:fields];
    () = msg![env;store setCookiesForHTTPResponse:response userIdentifier:one];
    release(env, response);
    let found: id = msg![env;store cookiesForURL:origin userIdentifier:one];
    check_cookies(
        env,
        found,
        &[
            ("bridge", "original"),
            ("partition", "account-one"),
            ("account", "user"),
            ("global", "shared"),
        ],
    );
    let found: id = msg![env;foundation cookiesForURL:origin];
    check_cookies(env, found, &[("bridge", "original")]);
    let match_properties: id = msg_class![env;NSMutableDictionary dictionary];
    put(env, match_properties, "Name", "partition");
    () = msg![env;store removeCookiesWithProperties:match_properties];
    let found: id = msg![env;store cookiesForURL:origin userIdentifier:one];
    check_cookies(
        env,
        found,
        &[
            ("bridge", "original"),
            ("account", "user"),
            ("global", "shared"),
        ],
    );
    () = msg![env;store removeAllCookies];
    for user in [nil, one, two] {
        let found: id = msg![env;store allCookiesForUserIdentifier:user];
        assert_eq!(count(env, found), 0);
    }
    let found: id = msg![env;foundation cookiesForURL:origin];
    assert_eq!(count(env, found), 0);
    eprintln!("[CI-STORE-COOKIE-TEST] shared HTTP jar, secure/domain matching, isolated explicit user IDs, original custom response headers and deletion passed");
}

fn verify_date_and_domain(env: &mut Environment, foundation: id) {
    let formatter: id = msg_class![env;NSDateFormatter new];
    let locale = text(env, "en_US_POSIX");
    let locale: id = msg_class![env;NSLocale localeWithLocaleIdentifier:locale];
    let gmt: id = msg_class![env;NSTimeZone timeZoneForSecondsFromGMT:0i32];
    let format = text(env, "EEE, dd MMM yyyy HH:mm:ss zzz");
    () = msg![env;formatter setLocale:locale];
    () = msg![env;formatter setTimeZone:gmt];
    () = msg![env;formatter setDateFormat:format];
    let bad = text(env, "not a date");
    let invalid: id = msg![env;formatter dateFromString:bad];
    assert_eq!(invalid, nil);
    let past = text(env, "Sun, 06 Nov 1994 08:49:37 GMT");
    let past: id = msg![env;formatter dateFromString:past];
    let timestamp: f64 = msg![env;past timeIntervalSince1970];
    assert_eq!(timestamp, 784111777.0);
    let future = text(env, "Sat, 01 Jan 2050 00:00:00 GMT");
    let future: id = msg![env;formatter dateFromString:future];
    let timestamp: f64 = msg![env;future timeIntervalSince1970];
    assert_eq!(timestamp, 2524608000.0);
    release(env, formatter);

    let store: id = msg_class![env;SSVCookieStorage sharedStorage];
    let global = -1i32;
    let global: id = msg_class![env;NSNumber numberWithInt:global];
    let user: id = msg_class![env;NSNumber numberWithInt:42i32];
    let expires = text(env, "Expires");
    for (owner, name, value, path, expiry, secure) in [
        (global, "session", "public", "/", future, false),
        (global, "expired", "old", "/", past, false),
        (global, "limited", "private", "/inbox", future, true),
        (user, "session", "personal", "/", future, false),
    ] {
        let props: id = msg_class![env;NSMutableDictionary dictionary];
        put(env, props, "Name", name);
        put(env, props, "Value", value);
        put(env, props, "Path", path);
        put(env, props, "Domain", "example.invalid");
        if secure {
            put(env, props, "Secure", "TRUE");
        }
        () = msg![env;props setObject:expiry forKey:expires];
        let cookie: id = msg_class![env;NSHTTPCookie cookieWithProperties:props];
        assert_ne!(cookie, nil);
        let values: id = msg_class![env;NSArray arrayWithObject:cookie];
        () = msg![env;store setCookies:values forUserIdentifier:owner];
    }
    let root = url(env, "http://www.example.invalid/");
    let fields: id = msg![env;store cookieHeadersForURL:root userIdentifier:nil];
    let key = text(env, "Cookie");
    let header: id = msg![env;fields objectForKey:key];
    assert_ne!(header, nil);
    assert_eq!(ns_string::to_rust_string(env, header), "session=public");
    let secure = url(env, "https://www.example.invalid/inbox/messages");
    let all: id = msg![env;store cookiesForURL:secure userIdentifier:user];
    check_cookies(env, all, &[("session", "personal"), ("limited", "private")]);
    for path in [
        "https://www.example.invalid/other",
        "http://www.example.invalid/inbox",
    ] {
        let target = url(env, path);
        let found: id = msg![env;store cookiesForURL:target userIdentifier:nil];
        check_cookies(env, found, &[("session", "public")]);
    }
    let other = url(env, "https://badexample.invalid/inbox");
    let found: id = msg![env;store cookiesForURL:other userIdentifier:user];
    check_cookies(env, found, &[]);
    let found: id = msg![env;foundation cookiesForURL:secure];
    check_cookies(env, found, &[]);
    () = msg![env;store removeAllCookies];
    let found: id = msg![env;store cookiesForURL:secure userIdentifier:user];
    check_cookies(env, found, &[]);
    eprintln!("[CI-DATE-COOKIE-TEST] RFC1123 dates, expiry, parent domain, path, secure, global and account precedence passed");
}
