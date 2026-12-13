//! Real iOS NSURLSession bytes, redirects, HTTP errors, cookies and timeouts.
use crate::{
    frameworks::foundation::{native_http, ns_data, ns_string},
    objc::{id, msg, msg_class, nil, objc_classes, release, retain, ClassExports},
    Environment,
};
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering::SeqCst};
use std::time::Instant;
static PHASE: AtomicU32 = AtomicU32::new(0);
static CANCEL: AtomicBool = AtomicBool::new(false);
static STORE_PHASE: AtomicU32 = AtomicU32::new(0);
static QUEUE: AtomicU32 = AtomicU32::new(0);
fn check_queue(env: &mut Environment) {
    let current: id = msg_class![env;NSOperationQueue currentQueue];
    assert_eq!(current.to_bits(), QUEUE.load(SeqCst));
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation OldNewiOSHTTPDelegate:NSObject
- (())operation:(id)_op willSendRequest:(id)request {
    let key=ns_string::get_static_str(env,"User-Agent");
    let agent:id=msg![env;request valueForHTTPHeaderField:key];
    assert_ne!(agent,nil);
    let length:u32=msg![env;agent length];
    assert!(length>0);
    if env.options.network_access {
        assert_eq!(ns_string::to_rust_string(env,agent).as_ref(), "Guest/1.0");
    }
    assert_eq!(STORE_PHASE.swap(1,SeqCst),0);
}
- (())operation:(id)_op didReceiveResponse:(id)response {
    let status:i32=msg![env;response statusCode];
    assert_eq!(status,200);
    assert_eq!(STORE_PHASE.swap(2,SeqCst),1);
}
- (())operation:(id)_op finishedWithOutput:(id)data {
    assert_eq!(ns_data::to_rust_slice(env,data),b"POST:snapshot:\0\xff\x07");
    assert_eq!(STORE_PHASE.swap(3,SeqCst),2);
}
- (())operation:(id)_op failedWithError:(id)error {
    let code:i32=msg![env;error code];
    assert_eq!(code,-1009);
    assert_eq!(STORE_PHASE.swap(4,SeqCst),1);
}
- (())connection:(id)connection didReceiveResponse:(id)response {
    check_queue(env);assert_eq!(PHASE.swap(1,SeqCst),0);
    let status:i32=msg![env;response statusCode];assert_eq!(status,200);
    if CANCEL.load(SeqCst) {()=msg![env;connection cancel];}
}
- (())connection:(id)_connection didReceiveData:(id)data {
    check_queue(env);assert_eq!(PHASE.swap(2,SeqCst),1);
    assert_eq!(ns_data::to_rust_slice(env,data),b"GET::");
}
- (())connectionDidFinishLoading:(id)_connection {
    check_queue(env);assert_eq!(PHASE.swap(3,SeqCst),2);
}
- (())connection:(id)_connection didFailWithError:(id)error {
    let code:i32=msg![env;error code];panic!("native HTTP delegate failed: {}",code);
}
@end
};
fn make_request(env: &mut Environment, base: &str, path: &str) -> id {
    let text = ns_string::from_rust_string(env, format!("{base}{path}"));
    let url: id = msg_class![env;NSURL URLWithString:text];
    release(env, text);
    let request: id = msg_class![env;NSMutableURLRequest requestWithURL:url];
    () = msg![env;request setTimeoutInterval:15.0f64];
    request
}
pub(crate) fn run(env: &mut Environment) {
    verify_storage(env);
    let base = ns_string::get_static_str(
        env,
        "https://example.invalid/a/manifest.json?token=original",
    );
    let base: id = msg_class![env;NSURL URLWithString:base];
    for (relative, expected) in [
        ("js/main.js", "https://example.invalid/a/js/main.js"),
        ("../image.png", "https://example.invalid/image.png"),
        ("/root.png", "https://example.invalid/root.png"),
        ("?page=2", "https://example.invalid/a/manifest.json?page=2"),
        (
            "#section",
            "https://example.invalid/a/manifest.json?token=original#section",
        ),
        (
            "https://cdn.example.invalid/main.js",
            "https://cdn.example.invalid/main.js",
        ),
    ] {
        let relative = ns_string::get_static_str(env, relative);
        let url: id = msg_class![env;NSURL URLWithString:relative relativeToURL:base];
        let absolute: id = msg![env;url absoluteString];
        assert_eq!(ns_string::to_rust_string(env, absolute), expected);
    }
    let parent: id = msg![env;base URLByDeletingLastPathComponent];
    let name = ns_string::get_static_str(env, "resource name");
    let appended: id = msg![env;parent URLByAppendingPathComponent:name isDirectory:false];
    let path: id = msg![env;appended path];
    assert_eq!(ns_string::to_rust_string(env, path), "/a/resource name");
    let path = ns_string::get_static_str(env, "/tmp/asset%20 name/文.json");
    let file: id = msg_class![env;NSURL fileURLWithPath:path];
    let absolute: id = msg![env;file absoluteString];
    let text = ns_string::to_rust_string(env, absolute).into_owned();
    assert!(text.starts_with("file:///") && text.contains("%2520%20name"));
    let copy: id = msg_class![env;NSURL URLWithString:absolute];
    let decoded: id = msg![env;copy path];
    assert_eq!(
        ns_string::to_rust_string(env, decoded),
        "/tmp/asset%20 name/文.json"
    );
    let path = ns_string::get_static_str(env, "/tmp/assets");
    let directory: id = msg_class![env;NSURL fileURLWithPath:path isDirectory:true];
    let child = ns_string::get_static_str(env, "index.js");
    let resolved: id = msg_class![env;NSURL URLWithString:child relativeToURL:directory];
    let file: bool = msg![env;resolved isFileURL];
    assert!(file);
    let path: id = msg![env;resolved path];
    assert_eq!(ns_string::to_rust_string(env, path), "/tmp/assets/index.js");
    let initialized: id = msg_class![env;NSURL alloc];
    let initialized: id = msg![env;initialized initWithString:child relativeToURL:directory];
    let file: bool = msg![env;initialized isFileURL];
    assert!(file, "relative initializers must retain file URL semantics");
    let path: id = msg![env;initialized path];
    assert_eq!(ns_string::to_rust_string(env, path), "/tmp/assets/index.js");
    release(env, initialized);
    let mut status = plist::Dictionary::new();
    status.insert("authorization".into(), plist::Value::Integer(3u32.into()));
    status.insert("capabilities".into(), plist::Value::Integer(1u32.into()));
    for known in [
        plist::Value::Boolean(true),
        plist::Value::Integer(1u32.into()),
    ] {
        status.insert("capabilitiesKnown".into(), known);
        assert_eq!(crate::frameworks::private_media::online_media::account_status(&status),3);
    }
    for known in [
        plist::Value::Boolean(false),
        plist::Value::Integer(0u32.into()),
    ] {
        status.insert("capabilitiesKnown".into(), known);
        assert_eq!(crate::frameworks::private_media::online_media::account_status(&status),0);
    }
    status.insert("capabilitiesKnown".into(), plist::Value::Boolean(true));
    for (bits, expected) in [(0u32, 0), (1, 3), (2, 2), (3, 3), (256, 0)] {
        status.insert("capabilities".into(), plist::Value::Integer(bits.into()));
        assert_eq!(
            crate::frameworks::private_media::online_media::account_status(&status),
            expected
        );
    }
    status.insert("capabilities".into(), plist::Value::Integer(1u32.into()));
    status.insert("authorization".into(), plist::Value::Integer(2u32.into()));
    assert_eq!(crate::frameworks::private_media::online_media::account_status(&status),0);
    let base = std::env::var("OLDNEWIOS_HTTP_FIXTURE").expect("HTTP fixture was not started");
    let saved = env.options.network_access;
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let request = make_request(env, &base, "/echo");
    env.options.network_access = false;
    let defaults:id=msg_class![env;NSUserDefaults standardUserDefaults];
    let capability_key=ns_string::get_static_str(env,"_MPCloudServiceStatusControllerSubscriptionAvailability");
    let saved_capability:id=msg![env;defaults objectForKey:capability_key];retain(env,saved_capability);
    let cloud:id=msg_class![env;MPCloudServiceStatusController sharedController];
    let bag:id=msg_class![env;NSMutableDictionary dictionary];let service=ns_string::get_static_str(env,"musicSubscription");
    let config:id=msg_class![env;NSDictionary dictionary];()=msg![env;bag setObject:config forKey:service];
    ()=msg![env;cloud _updateWithURLBagDictionary:bag];
    let available:bool=msg![env;cloud isSubscriptionAvailable];assert!(available);
    ()=msg![env;cloud _updateWithURLBagDictionary:nil];
    let available:bool=msg![env;cloud isSubscriptionAvailable];assert!(available,"offline errors preserve actual cached service capability");
    let coordinator: id = msg_class![env;SSVSubscriptionStatusCoordinator sharedCoordinator];
    assert_ne!(coordinator, nil);
    let offline: id = msg![env;coordinator lastKnownStatus];
    assert_ne!(offline, nil);
    let account: i32 = msg![env;offline accountStatus];
    let capabilities:u64=msg![env;offline MP_capabilities];assert_eq!(capabilities,0);
    let identity: id = msg![env;offline accountIdentifier];
    let subscribed: bool = msg![env;offline isSubscribed];
    let terms: u64 = msg![env;offline latestStoreTermsVersion];
    assert_eq!((account, identity, subscribed, terms), (0, nil, false, 0));
    ()=msg![env;bag removeAllObjects];()=msg![env;cloud _updateWithURLBagDictionary:bag];
    let available:bool=msg![env;cloud isSubscriptionAvailable];assert!(!available);
    if saved_capability==nil{()=msg![env;defaults removeObjectForKey:capability_key];}
    else{()=msg![env;defaults setObject:saved_capability forKey:capability_key];}release(env,saved_capability);
    log!("[CI-SERVICE-STATUS] unknown, authorization, eligibility and playback distinguished");
    let (response, data, error) = native_http::perform(env, request, nil);
    assert_eq!((response, data), (nil, nil));
    let code: i32 = msg![env;error code];
    assert_eq!(code, -1009);
    env.options.network_access = true;
    let method = ns_string::get_static_str(env, "POST");
    () = msg![env;request setHTTPMethod:method];
    let name = ns_string::get_static_str(env, "X-Probe");
    let value = ns_string::get_static_str(env, "snapshot");
    () = msg![env;request setValue:value forHTTPHeaderField:name];
    let bytes = env.mem.alloc(3);
    env.mem
        .bytes_at_mut(bytes.cast(), 3)
        .copy_from_slice(&[0, 255, 7]);
    let ptr = bytes.cast_const().cast_void();
    let body: id = msg_class![env;NSData dataWithBytes:ptr length:3u32];
    env.mem.free(bytes.cast());
    () = msg![env;request setHTTPBody:body];
    let out_response = env.mem.alloc_and_write(nil);
    let out_error = env.mem.alloc_and_write(nil);
    let data: id = msg_class![env;NSURLConnection sendSynchronousRequest:request returningResponse:out_response error:out_error];
    assert_eq!(env.mem.read(out_error), nil);
    let response = env.mem.read(out_response);
    let status: i32 = msg![env;response statusCode];
    assert_eq!(status, 200);
    assert_eq!(
        ns_data::to_rust_slice(env, data),
        b"POST:snapshot:\0\xff\x07"
    );
    let length: i64 = msg![env;response expectedContentLength];
    assert_eq!(length, 17);
    verify_store_request(env, request);
    let redirect = make_request(env, &base, "/redirect");
    let (response, _, error) = native_http::perform(env, redirect, nil);
    assert_eq!(error, nil);
    let url: id = msg![env;response URL];
    let url: id = msg![env;url absoluteString];
    assert!(ns_string::to_rust_string(env, url).ends_with("/echo"));
    let missing = make_request(env, &base, "/missing");
    let (response, _, error) = native_http::perform(env, missing, nil);
    assert_eq!(error, nil);
    let status: i32 = msg![env;response statusCode];
    assert_eq!(
        status, 404,
        "HTTP errors are responses, not transport failures"
    );
    let set_cookie = make_request(env, &base, "/set-cookie");
    let (_, _, error) = native_http::perform(env, set_cookie, nil);
    assert_eq!(error, nil);
    let cookie = make_request(env, &base, "/cookie");
    let (_, data, error) = native_http::perform(env, cookie, nil);
    assert_eq!(error, nil);
    assert!(std::str::from_utf8(ns_data::to_rust_slice(env, data))
        .unwrap()
        .contains("transport_probe=retained"));
    let slow = make_request(env, &base, "/slow");
    () = msg![env;slow setTimeoutInterval:0.3f64];
    let begin = Instant::now();
    let (_, _, error) = native_http::perform(env, slow, nil);
    assert_ne!(error, nil);
    let code: i32 = msg![env;error code];
    assert_eq!(code, -1001);
    assert!(begin.elapsed().as_secs() < 8);
    let queue: id = msg_class![env;NSOperationQueue new];
    QUEUE.store(queue.to_bits(), SeqCst);
    let delegate: id = msg_class![env;OldNewiOSHTTPDelegate new];
    for cancel in [false, true] {
        PHASE.store(0, SeqCst);
        CANCEL.store(cancel, SeqCst);
        () = msg![env;queue setSuspended:true];
        let request = make_request(env, &base, "/echo");
        let connection: id = msg_class![env;NSURLConnection alloc];
        let connection: id =
            msg![env;connection initWithRequest:request delegate:delegate startImmediately:false];
        () = msg![env;connection setDelegateQueue:queue];
        () = msg![env;connection start];
        assert_eq!(PHASE.load(SeqCst), 0);
        () = msg![env;queue setSuspended:false];
        let begin = Instant::now();
        loop {
            crate::frameworks::foundation::ns_operation::pump(env);
            let count: u32 = msg![env;queue operationCount];
            if count == 0 {
                break;
            }
            assert!(begin.elapsed().as_secs() < 10);
            env.sleep(std::time::Duration::from_millis(2));
        }
        assert_eq!(PHASE.load(SeqCst), if cancel { 1 } else { 3 });
        release(env, connection);
    }
    release(env, delegate);
    release(env, queue);
    env.mem.free(out_response.cast());
    env.mem.free(out_error.cast());
    env.options.network_access = saved;
    release(env, pool);
    log!("[CI-HTTP-TRANSPORT] real native HTTP binary POST, status/length, redirects, 404, scoped cookies, timeout, network-disabled error, delegate order/queue and cancellation passed");
}

fn verify_store_request(env: &mut Environment, request: id) {
    let delegate: id = msg_class![env;OldNewiOSHTTPDelegate new];
    for enabled in [false, true] {
        env.options.network_access = enabled;
        STORE_PHASE.store(0, SeqCst);
        let props: id = msg_class![env;SSMutableURLRequestProperties alloc];
        let props: id = msg![env;props initWithURLRequest:request];
        if enabled {
            let key = ns_string::get_static_str(env, "user-agent");
            let ua = ns_string::get_static_str(env, "Guest/1.0");
            () = msg![env;props setValue:ua forHTTPHeaderField:key];
        }
        let op: id = msg_class![env;ISStoreURLOperation new];
        () = msg![env;op setRequestProperties:props];
        let field = ns_string::get_static_str(env, "X-Probe");
        let other = ns_string::get_static_str(env, "different");
        () = msg![env;props setValue:other forHTTPHeaderField:field];
        release(env, props);
        () = msg![env;op setDelegate:delegate];
        () = msg![env;op start];
        let success: bool = msg![env;op success];
        assert_eq!(success, enabled);
        assert_eq!(STORE_PHASE.load(SeqCst), if enabled { 3 } else { 4 });
        release(env, op);
    }
    let cancelled: id = msg_class![env;ISStoreURLOperation new];
    () = msg![env;cancelled cancel];
    () = msg![env;cancelled start];
    let done: bool = msg![env;cancelled isFinished];
    assert!(done);
    release(env, cancelled);
    release(env, delegate);
    eprintln!("[CI-STORE-REQUEST] snapshot, network denial, HTTP result, delegate order and cancellation passed");
}

fn verify_storage(env: &mut Environment) {
    let key = ns_string::get_static_str(env, "key");
    let value = ns_string::get_static_str(env, "saved");
    let root: id = msg_class![env;NSDictionary dictionaryWithObject:value forKey:key];
    let error = env.mem.alloc_and_write(nil);
    let detected = env.mem.alloc_and_write(0u32);
    for format in [100u32, 200u32] {
        let data: id = msg_class![env;NSPropertyListSerialization dataWithPropertyList:root format:format options:0u32 error:error];
        assert_ne!(data, nil);
        let result: id = msg_class![env;NSPropertyListSerialization propertyListWithData:data options:0u32 format:detected error:error];
        assert_eq!(env.mem.read(error), nil);
        assert_eq!(env.mem.read(detected), format);
        let read: id = msg![env;result objectForKey:key];
        assert_eq!(ns_string::to_rust_string(env, read), "saved");
    }
    let cycle: id = msg_class![env;NSMutableArray new];
    () = msg![env;cycle addObject:cycle];
    let invalid: id = msg_class![env;NSPropertyListSerialization dataWithPropertyList:cycle format:200u32 options:0u32 error:error];
    assert_eq!(invalid, nil);
    assert_ne!(env.mem.read(error), nil);
    () = msg![env;cycle removeAllObjects];
    release(env, cycle);
    env.mem.free(detected.cast());
    env.mem.free(error.cast());
    eprintln!("[CI-PLIST-WRITE] XML, binary and cyclic graph rejection passed");
}
