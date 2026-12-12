/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Foundation cookies use native parsing/validation and the transport's jar.
use super::{
    native_http, ns_array, ns_property_list_serialization as property_list, ns_string, NSUInteger,
};
use crate::dyld::{ConstantExports, HostConstant};
use crate::{
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, release, retain, HostObject, NSZonePtr,
    },
    Environment,
};
use plist::{Dictionary, Value};

#[derive(Default)]
struct Cookie {
    value: Dictionary,
}
impl HostObject for Cookie {}
pub(crate) fn operation(
    env: &mut Environment,
    name: &str,
    fields: impl IntoIterator<Item = (&'static str, Value)>,
) -> Dictionary {
    let mut fields: Dictionary = fields.into_iter().map(|(k, v)| (k.to_owned(), v)).collect();
    fields.insert("operation".into(), Value::String(name.into()));
    let result = native_http::cookies(env, fields);
    if let Some(error) = result.get("error").and_then(Value::as_string) {
        log!("[HTTP-COOKIE] {} failed: {}", name, error);
    }
    result
}
fn object(env: &mut Environment, value: Option<Value>) -> id {
    value
        .map(|v| {
            let obj = property_list::deserialize_plist(env, &v, 0);
            autorelease(env, obj)
        })
        .unwrap_or(nil)
}
fn field(env: &mut Environment, cookie: id, name: &str) -> id {
    let value = env.objc.borrow::<Cookie>(cookie).value.get(name).cloned();
    object(env, value)
}
pub(crate) fn url(env: &mut Environment, url: id) -> Value {
    let value: id = msg![env;url absoluteString];
    Value::String(if value == nil {
        String::new()
    } else {
        ns_string::to_rust_string(env, value).into_owned()
    })
}
pub(crate) fn properties_input(env: &mut Environment, input: id) -> Value {
    let mut result = Dictionary::new();
    if input == nil {
        return Value::Dictionary(result);
    }
    let keys: id = msg![env;input allKeys];
    let count: NSUInteger = msg![env;keys count];
    for i in 0..count {
        let key: id = msg![env;keys objectAtIndex:i];
        let value: id = msg![env;input objectForKey:key];
        let key = ns_string::to_rust_string(env, key).into_owned();
        let class = env.objc.get_known_class("NSURL", &mut env.mem);
        let is_url: bool = msg![env;value isKindOfClass:class];
        let value = if is_url {
            url(env, value)
        } else {
            property_list::serialize_plist(env, value)
        };
        result.insert(key, value);
    }
    Value::Dictionary(result)
}
pub(crate) fn properties(env: &mut Environment, cookie: id) -> Value {
    let properties: id = msg![env;cookie properties];
    properties_input(env, properties)
}
pub(crate) fn cookie_list(env: &mut Environment, cookies: id) -> Value {
    let count: NSUInteger = msg![env;cookies count];
    Value::Array(
        (0..count)
            .map(|i| {
                let cookie: id = msg![env;cookies objectAtIndex:i];
                properties(env, cookie)
            })
            .collect(),
    )
}
pub(crate) fn list_result(env: &mut Environment, result: Dictionary) -> id {
    let mut cookies = Vec::new();
    if let Some(values) = result.get("cookies").and_then(Value::as_array) {
        let class = env.objc.get_known_class("NSHTTPCookie", &mut env.mem);
        for value in values {
            if let Some(value) = value.as_dictionary() {
                cookies.push(env.objc.alloc_object(
                    class,
                    Box::new(Cookie {
                        value: value.clone(),
                    }),
                    &mut env.mem,
                ));
            }
        }
    }
    let array = ns_array::from_vec(env, cookies);
    autorelease(env, array)
}
pub const CLASSES: crate::objc::ClassExports = objc_classes! {
(env,this,_cmd);
@implementation NSHTTPCookie:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Cookie>::default(),&mut env.mem)}
+ (id)cookieWithProperties:(id)properties {let cookie:id=msg![env;this alloc];let cookie:id=msg![env;cookie initWithProperties:properties];autorelease(env,cookie)}
+ (id)cookiesWithResponseHeaderFields:(id)headers forURL:(id)target {
    let headers=if headers==nil{Value::Dictionary(Dictionary::new())}else{property_list::serialize_plist(env,headers)};
    let url=url(env,target);let result=operation(env,"response",[("headers",headers),("url",url)]);list_result(env,result)
}
+ (id)requestHeaderFieldsWithCookies:(id)cookies {
    let cookies=cookie_list(env,cookies);let result=operation(env,"headers",[("cookies",cookies)]);object(env,result.get("headers").cloned())
}
- (id)initWithProperties:(id)properties {
    let properties=properties_input(env,properties);let result=operation(env,"create",[("properties",properties)]);
    if let Some(value)=result.get("cookie").and_then(Value::as_dictionary){env.objc.borrow_mut::<Cookie>(this).value=value.clone();this}else{release(env,this);nil}
}
- (id)properties {
    let value=field(env,this,"properties");if value==nil{return nil;}
    let result:id=msg![env;value mutableCopy];
    for key in ["OriginURL","CommentURL"] {
        let key=ns_string::get_static_str(env,key);let text:id=msg![env;result objectForKey:key];
        if text!=nil{let url:id=msg_class![env;NSURL URLWithString:text];if url!=nil{()=msg![env;result setObject:url forKey:key];}}
    }
    autorelease(env,result)
}
- (id)name {field(env,this,"name")}
- (id)value {field(env,this,"value")}
- (id)domain {field(env,this,"domain")}
- (id)path {field(env,this,"path")}
- (id)expiresDate {field(env,this,"expiresDate")}
- (id)comment {field(env,this,"comment")}
- (id)commentURL {let text=field(env,this,"commentURL");if text==nil{nil}else{msg_class![env;NSURL URLWithString:text]}}
- (id)portList {field(env,this,"portList")}
- (NSUInteger)version {env.objc.borrow::<Cookie>(this).value.get("version").and_then(Value::as_unsigned_integer).unwrap_or(0)as NSUInteger}
- (bool)isSecure {env.objc.borrow::<Cookie>(this).value.get("secure").and_then(Value::as_boolean).unwrap_or(false)}
- (bool)isHTTPOnly {env.objc.borrow::<Cookie>(this).value.get("httpOnly").and_then(Value::as_boolean).unwrap_or(false)}
- (bool)isSessionOnly {env.objc.borrow::<Cookie>(this).value.get("sessionOnly").and_then(Value::as_boolean).unwrap_or(false)}
- (id)copyWithZone:(NSZonePtr)_zone {retain(env,this);this}
- (())dealloc {env.objc.dealloc_object(this,&mut env.mem)}
@end
};
pub const CONSTANTS: ConstantExports = &[
    ("_NSHTTPCookieComment", HostConstant::NSString("Comment")),
    (
        "_NSHTTPCookieCommentURL",
        HostConstant::NSString("CommentURL"),
    ),
    ("_NSHTTPCookieDiscard", HostConstant::NSString("Discard")),
    ("_NSHTTPCookieDomain", HostConstant::NSString("Domain")),
    ("_NSHTTPCookieExpires", HostConstant::NSString("Expires")),
    ("_NSHTTPCookieMaximumAge", HostConstant::NSString("Max-Age")),
    ("_NSHTTPCookieName", HostConstant::NSString("Name")),
    (
        "_NSHTTPCookieOriginURL",
        HostConstant::NSString("OriginURL"),
    ),
    ("_NSHTTPCookiePath", HostConstant::NSString("Path")),
    ("_NSHTTPCookiePort", HostConstant::NSString("Port")),
    ("_NSHTTPCookieSecure", HostConstant::NSString("Secure")),
    ("_NSHTTPCookieValue", HostConstant::NSString("Value")),
    ("_NSHTTPCookieVersion", HostConstant::NSString("Version")),
    (
        "_NSHTTPCookieManagerAcceptPolicyChangedNotification",
        HostConstant::NSString("com.apple.Foundation.NSHTTPCookieManagerAcceptPolicyChanged"),
    ),
    (
        "_NSHTTPCookieManagerCookiesChangedNotification",
        HostConstant::NSString("NSHTTPCookieManagerCookiesChangedNotification"),
    ),
];
