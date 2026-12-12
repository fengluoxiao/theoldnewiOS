/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Per-environment native Cookie jar shared with NSURLSession.
use super::{ns_http_cookie as cookie, NSInteger};
use crate::objc::{id, msg, nil, objc_classes, HostObject, NSZonePtr};
use plist::Value;
#[derive(Default)]
pub struct State {
    shared: id,
}
#[derive(Default)]
struct Storage;
impl HostObject for Storage {}
pub const CLASSES: crate::objc::ClassExports = objc_classes! {
(env,this,_cmd);
@implementation NSHTTPCookieStorage:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::new(Storage),&mut env.mem)}
+ (id)sharedHTTPCookieStorage {
    let shared=env.framework_state.foundation.ns_http_cookie_storage.shared;
    if shared!=nil{return shared;}
    let shared:id=msg![env;this new];env.framework_state.foundation.ns_http_cookie_storage.shared=shared;shared
}
- (NSInteger)cookieAcceptPolicy {cookie::operation(env,"policy",[]).get("policy").and_then(Value::as_signed_integer).unwrap_or(2)as NSInteger}
- (())setCookieAcceptPolicy:(NSInteger)policy {cookie::operation(env,"policy",[("policy",Value::Integer(policy.into()))]);}
- (id)cookies {let result=cookie::operation(env,"get",[]);cookie::list_result(env,result)}
- (id)cookiesForURL:(id)url {let url=cookie::url(env,url);let result=cookie::operation(env,"get",[("url",url)]);cookie::list_result(env,result)}
- (())setCookie:(id)value {if value!=nil{let properties=cookie::properties(env,value);cookie::operation(env,"set",[("properties",properties)]);}}
- (())setCookies:(id)cookies forURL:(id)url mainDocumentURL:(id)main {
    let cookies=cookie::cookie_list(env,cookies);let url=cookie::url(env,url);let main=cookie::url(env,main);
    cookie::operation(env,"setForURL",[("cookies",cookies),("url",url),("main",main)]);
}
- (())deleteCookie:(id)value {if value!=nil{let properties=cookie::properties(env,value);cookie::operation(env,"delete",[("properties",properties)]);}}
- (())dealloc {env.objc.dealloc_object(this,&mut env.mem)}
@end
};
