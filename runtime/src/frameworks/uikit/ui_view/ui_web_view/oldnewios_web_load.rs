/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Run-loop delivery for every UIWebView client, including failed navigation.
use super::*;

pub(super) fn queue(env: &mut Environment, view: id, error: i32, notify_start: bool) {
    let old = {
        let host = env.objc.borrow_mut::<UIWebViewHostObject>(view);
        std::mem::replace(&mut host.pending_load_timer, nil)
    };
    if old != nil {
        () = msg![env; old invalidate];
        release(env, old);
    }
    let selector = env.objc.register_host_selector("_oldnewios_deliverWebLoad:".into(), &mut env.mem);
    let timer: id = msg_class![env; NSTimer scheduledTimerWithTimeInterval:0.0001f64 target:view selector:selector userInfo:nil repeats:false];
    retain(env, timer);
    let host = env.objc.borrow_mut::<UIWebViewHostObject>(view);
    host.pending_load_timer = timer;
    host.pending_load_error = error;
    host.pending_load_start = notify_start;
    host.loading = true;
}

fn responds(env: &mut Environment, delegate: id, selector: &str) -> bool {
    if delegate == nil { return false; }
    let selector = env.objc.register_host_selector(selector.into(), &mut env.mem);
    msg![env; delegate respondsToSelector:selector]
}

pub(super) fn deliver(env: &mut Environment, view: id, timer: id) {
    let (pending, start, delegate) = {
        let host = env.objc.borrow::<UIWebViewHostObject>(view);
        (host.pending_load_timer, host.pending_load_start, host.delegate)
    };
    if pending != timer { return; }
    if start && responds(env, delegate, "webViewDidStartLoad:") {
        () = msg![env; delegate webViewDidStartLoad:view];
    }
    // A delegate may cancel or replace navigation from its start callback.
    let (code, delegate) = {
        let host = env.objc.borrow_mut::<UIWebViewHostObject>(view);
        if host.pending_load_timer != timer { return; }
        host.pending_load_timer = nil;
        host.loading = false;
        (host.pending_load_error, host.delegate)
    };
    release(env, timer);
    if code == 0 {
        if responds(env, delegate, "webViewDidFinishLoad:") {
            () = msg![env; delegate webViewDidFinishLoad:view];
        }
    } else if responds(env, delegate, "webView:didFailLoadWithError:") {
        let domain = ns_string::get_static_str(env, "NSURLErrorDomain");
        let error: id = msg_class![env; NSError errorWithDomain:domain code:code userInfo:nil];
        log!("UIWebView deferred navigation failure: {}", code);
        () = msg![env; delegate webView:view didFailLoadWithError:error];
    }
}
