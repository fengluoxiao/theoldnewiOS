//! Real native iOS cookie semantics, with no external network dependency.
use crate::{
    frameworks::foundation::{ns_string, NSUInteger},
    objc::{id, msg, msg_class, nil},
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
    () = msg![env;pool drain];
    eprintln!("[CI-HTTP-COOKIE-TEST] native iOS27 validation, URL properties, response parsing, secure/domain/path matching, replacement, deletion and accept policy passed");
}
