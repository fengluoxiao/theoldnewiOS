/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! NSURLSession transport. Only owned property-list values cross the ABI.
use super::{ns_data, ns_property_list_serialization as property_list, ns_string};
use crate::{
    objc::{autorelease, id, msg, msg_class, nil, release},
    Environment,
};
use plist::{Dictionary, Value};
use std::{
    ffi::c_void,
    io::Cursor,
    time::{Duration, Instant},
};

#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_http_session_create() -> *mut c_void;
    fn oldnewios_http_session_destroy(session: *mut c_void);
    fn oldnewios_http_start(session: *mut c_void, bytes: *const u8, length: u32) -> *mut c_void;
    fn oldnewios_http_result_copy(task: *mut c_void, length: *mut u32) -> *mut c_void;
    fn oldnewios_http_task_destroy(task: *mut c_void);
    fn oldnewios_http_bytes_free(bytes: *mut c_void);
    fn oldnewios_http_cookies(
        session: *mut c_void,
        bytes: *const u8,
        length: u32,
        out_length: *mut u32,
    ) -> *mut c_void;
    fn oldnewios_cloud_query_start() -> *mut c_void;
    fn oldnewios_storefront_copy(length: *mut u32) -> *mut c_void;
}
#[derive(Default)]
pub(super) struct State {
    session: usize,
    requests: u32,
}
impl Drop for State {
    fn drop(&mut self) {
        #[cfg(target_os = "ios")]
        if self.session != 0 {
            unsafe {
                oldnewios_http_session_destroy(self.session as *mut c_void);
            }
        }
    }
}
pub(super) fn cookies(env: &mut Environment, fields: Dictionary) -> Dictionary {
    #[cfg(target_os = "ios")]
    {
        let mut bytes = Vec::new();
        Value::Dictionary(fields)
            .to_writer_binary(&mut bytes)
            .unwrap();
        if env.framework_state.foundation.native_http.session == 0 {
            let session = env.on_parent_stack_in_coroutine(|_, _| unsafe {
                oldnewios_http_session_create() as usize
            });
            env.framework_state.foundation.native_http.session = session;
        }
        let session = env.framework_state.foundation.native_http.session;
        return env.on_parent_stack_in_coroutine(move |_, _| unsafe {
            if session == 0 {
                return Dictionary::new();
            }
            let mut length = 0;
            let result = oldnewios_http_cookies(
                session as *mut c_void,
                bytes.as_ptr(),
                bytes.len().try_into().unwrap(),
                &mut length,
            );
            if result.is_null() {
                return Dictionary::new();
            }
            let value = Value::from_reader(Cursor::new(std::slice::from_raw_parts(
                result.cast::<u8>(),
                length as usize,
            )));
            oldnewios_http_bytes_free(result);
            value
                .ok()
                .and_then(|v| v.into_dictionary())
                .unwrap_or_default()
        });
    }
    #[cfg(not(target_os = "ios"))]
    {
        let _ = (env, fields);
        Dictionary::new()
    }
}
pub(crate) struct Task(usize);
impl Drop for Task {
    fn drop(&mut self) {
        #[cfg(target_os = "ios")]
        if self.0 != 0 {
            unsafe {
                oldnewios_http_task_destroy(self.0 as *mut c_void);
            }
        }
    }
}
impl Task {
    pub(crate) fn poll(&self) -> Option<Value> {
        #[cfg(target_os = "ios")]
        unsafe {
            let mut length = 0;
            let bytes = oldnewios_http_result_copy(self.0 as *mut c_void, &mut length);
            if bytes.is_null() {
                return None;
            }
            let result = Value::from_reader(Cursor::new(std::slice::from_raw_parts(
                bytes.cast::<u8>(),
                length as usize,
            )));
            oldnewios_http_bytes_free(bytes);
            return Some(result.unwrap_or_else(|_| Value::Dictionary(Dictionary::new())));
        }
        #[cfg(not(target_os = "ios"))]
        None
    }
}
pub(crate) fn current_storefront() -> Option<String> {
    #[cfg(target_os = "ios")]
    unsafe {
        let mut length = 0;
        let ptr = oldnewios_storefront_copy(&mut length);
        if ptr.is_null() { return None; }
        let bytes = std::slice::from_raw_parts(ptr.cast::<u8>(), length as usize);
        let identifier = std::str::from_utf8(bytes).ok().filter(|s| !s.is_empty()).map(str::to_owned);
        oldnewios_http_bytes_free(ptr);
        identifier
    }
    #[cfg(not(target_os = "ios"))]
    { None }
}

pub(crate) fn cloud_query() -> Option<Task> {
    #[cfg(target_os = "ios")]
    unsafe {
        let p = oldnewios_cloud_query_start();
        return (!p.is_null()).then_some(Task(p as usize));
    }
    #[cfg(not(target_os = "ios"))]
    None
}
pub(crate) fn error(env: &mut Environment, code: i32, description: &str) -> id {
    let domain = ns_string::get_static_str(env, "NSURLErrorDomain");
    named_error(env, domain, code, description)
}
fn named_error(env: &mut Environment, domain: id, code: i32, description: &str) -> id {
    let key = ns_string::get_static_str(env, "NSLocalizedDescription");
    let text = ns_string::from_rust_string(env, description.to_owned());
    let info: id = msg_class![env;NSDictionary dictionaryWithObject:text forKey:key];
    release(env, text);
    msg_class![env;NSError errorWithDomain:domain code:code userInfo:info]
}
pub(crate) fn start(env: &mut Environment, request: id) -> Result<Task, id> {
    if !env.options.network_access {
        return Err(error(
            env,
            -1009,
            "Network access is disabled for this application.",
        ));
    }
    if request == nil {
        return Err(error(env, -1000, "The URL request is nil."));
    }
    env.framework_state.foundation.native_http.requests = env
        .framework_state
        .foundation
        .native_http
        .requests
        .saturating_add(1);
    let url: id = msg![env;request URL];
    let url: id = msg![env;url absoluteString];
    if url == nil {
        return Err(error(env, -1000, "The request has no URL."));
    }
    let stream: id = msg![env;request HTTPBodyStream];
    if stream != nil {
        return Err(error(
            env,
            -1002,
            "HTTP body streams are not implemented by this transport.",
        ));
    }
    let method: id = msg![env;request HTTPMethod];
    let headers: id = msg![env;request allHTTPHeaderFields];
    let body: id = msg![env;request HTTPBody];
    let timeout: f64 = msg![env;request timeoutInterval];
    let policy: u32 = msg![env;request cachePolicy];
    let cookies: bool = msg![env;request HTTPShouldHandleCookies];
    let cellular: bool = msg![env;request allowsCellularAccess];
    let mut d = Dictionary::new();
    d.insert(
        "url".into(),
        Value::String(ns_string::to_rust_string(env, url).into_owned()),
    );
    if method != nil {
        d.insert(
            "method".into(),
            Value::String(ns_string::to_rust_string(env, method).into_owned()),
        );
    }
    if headers != nil {
        d.insert(
            "headers".into(),
            property_list::serialize_plist(env, headers),
        );
    }
    if body != nil {
        d.insert(
            "body".into(),
            Value::Data(ns_data::to_rust_slice(env, body).to_vec()),
        );
    }
    d.insert(
        "timeout".into(),
        Value::Real(if timeout.is_finite() && timeout > 0.0 {
            timeout
        } else {
            60.0
        }),
    );
    d.insert("cachePolicy".into(), Value::Integer(policy.into()));
    d.insert("cookies".into(), Value::Boolean(cookies));
    d.insert("cellular".into(), Value::Boolean(cellular));
    let mut bytes = Vec::new();
    Value::Dictionary(d).to_writer_binary(&mut bytes).unwrap();
    #[cfg(target_os = "ios")]
    unsafe {
        let state = &mut env.framework_state.foundation.native_http;
        if state.session == 0 {
            state.session = oldnewios_http_session_create() as usize;
        }
        if state.session != 0 {
            let p = oldnewios_http_start(
                state.session as *mut c_void,
                bytes.as_ptr(),
                bytes.len().try_into().unwrap(),
            );
            if !p.is_null() {
                return Ok(Task(p as usize));
            }
        }
    }
    Err(error(
        env,
        -1009,
        "The native iOS HTTP transport is unavailable.",
    ))
}
fn guest_string(env: &mut Environment, d: &Dictionary, key: &str) -> id {
    d.get(key)
        .and_then(Value::as_string)
        .map(|s| {
            let s = ns_string::from_rust_string(env, s.to_owned());
            autorelease(env, s)
        })
        .unwrap_or(nil)
}
pub(crate) fn decode(env: &mut Environment, value: Value) -> (id, id, id) {
    let Some(d) = value.as_dictionary() else {
        return (nil, nil, error(env, -1017, "Invalid native HTTP response."));
    };
    let mut response = nil;
    let text = guest_string(env, d, "url");
    if text != nil {
        let url: id = msg_class![env;NSURL URLWithString:text];
        if let Some(status) = d.get("status").and_then(Value::as_signed_integer) {
            let headers = d
                .get("headers")
                .map(|v| property_list::deserialize_plist(env, v, 0))
                .unwrap_or(nil);
            let version = ns_string::get_static_str(env, "HTTP/1.1");
            response = msg_class![env;NSHTTPURLResponse alloc];
            response = msg![env;response initWithURL:url statusCode:(status as i32) HTTPVersion:version headerFields:headers];
            release(env, headers);
        } else {
            let mime = guest_string(env, d, "mime");
            let encoding = guest_string(env, d, "encoding");
            let length = d
                .get("length")
                .and_then(Value::as_signed_integer)
                .unwrap_or(-1);
            response = msg_class![env;NSURLResponse alloc];
            response = msg![env;response initWithURL:url MIMEType:mime expectedContentLength:(length.clamp(-1,i32::MAX as i64) as i32) textEncodingName:encoding];
        }
        autorelease(env, response);
        let mime = guest_string(env, d, "mime");
        let encoding = guest_string(env, d, "encoding");
        let length = d
            .get("length")
            .and_then(Value::as_signed_integer)
            .unwrap_or(-1);
        super::ns_url_response::native_metadata(
            env,
            response,
            d.contains_key("status"),
            mime,
            encoding,
            length,
        );
    }
    let data = d
        .get("body")
        .map(|v| {
            let data = property_list::deserialize_plist(env, v, 0);
            autorelease(env, data)
        })
        .unwrap_or(nil);
    let failure = if let Some(code) = d.get("errorCode").and_then(Value::as_signed_integer) {
        let domain = guest_string(env, d, "errorDomain");
        named_error(
            env,
            domain,
            code as i32,
            d.get("errorDescription")
                .and_then(Value::as_string)
                .unwrap_or("Request failed."),
        )
    } else {
        nil
    };
    if response == nil && failure == nil {
        return (
            nil,
            nil,
            error(env, -1017, "Native HTTP result has no response or error."),
        );
    }
    (response, data, failure)
}
pub(crate) fn perform(env: &mut Environment, request: id, connection: id) -> (id, id, id) {
    perform_cancellable(env, request, |env| {
        connection != nil
            && env
                .objc
                .borrow::<super::ns_url_connection::Connection>(connection)
                .cancelled
    })
}
pub(crate) fn perform_cancellable(
    env: &mut Environment,
    request: id,
    cancelled: impl Fn(&mut Environment) -> bool,
) -> (id, id, id) {
    if cancelled(env) {
        return (nil, nil, error(env, -999, "The request was cancelled."));
    }
    let task = match start(env, request) {
        Ok(task) => task,
        Err(error) => return (nil, nil, error),
    };
    let started = Instant::now();
    let timeout: f64 = msg![env;request timeoutInterval];
    let timeout = if timeout.is_finite() && timeout > 0.0 {
        timeout
    } else {
        60.0
    };
    loop {
        if cancelled(env) {
            return (nil, nil, error(env, -999, "The request was cancelled."));
        }
        if let Some(value) = task.poll() {
            if env.framework_state.foundation.native_http.requests <= 64 {
                if let Some(d) = value.as_dictionary() {
                    log!(
                        "[NATIVE-HTTP] status={:?} bytes={} error={:?}",
                        d.get("status").and_then(Value::as_signed_integer),
                        d.get("body")
                            .and_then(Value::as_data)
                            .map_or(0, |b| b.len()),
                        d.get("errorCode").and_then(Value::as_signed_integer)
                    );
                }
            }
            return decode(env, value);
        }
        if started.elapsed().as_secs_f64() > timeout + 5.0 {
            return (nil, nil, error(env, -1001, "The request timed out."));
        }
        env.sleep(Duration::from_millis(10));
    }
}
