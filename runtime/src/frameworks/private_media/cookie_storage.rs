/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! StoreServices cookie APIs share the environment's native HTTP cookies.
//! Explicit user identifiers have isolated ephemeral jars; no host store account
//! credentials are queried or synthesized.
use crate::{
    frameworks::foundation::{ns_http_cookie as cookie, ns_string, NSUInteger},
    objc::{id, msg, msg_class, nil, objc_classes, release, ClassExports, HostObject, NSZonePtr},
    Environment,
};
use plist::{Dictionary, Value};

#[derive(Default)]
pub(super) struct State {
    shared: id,
}
#[derive(Default)]
struct Storage {
    location: id,
}
impl HostObject for Storage {}
fn location(env: &mut Environment, this: id) -> String {
    let location = env.objc.borrow::<Storage>(this).location;
    if location == nil {
        String::new()
    } else {
        let value: id = msg![env;location description];
        ns_string::to_rust_string(env, value).into_owned()
    }
}
fn scope(env: &mut Environment, this: id, user: id) -> Option<String> {
    let location = location(env, this);
    let user = if user == nil {
        String::new()
    } else {
        let value: id = msg![env;user description];
        ns_string::to_rust_string(env, value).into_owned()
    };
    if location.is_empty() && user.is_empty() {
        None
    } else {
        Some(format!("store:{}:{}:{}", location.len(), location, user))
    }
}
fn operation(
    env: &mut Environment,
    this: id,
    user: id,
    name: &str,
    fields: impl IntoIterator<Item = (&'static str, Value)>,
) -> Dictionary {
    let mut fields: Vec<_> = fields.into_iter().collect();
    if let Some(scope) = scope(env, this, user) {
        fields.push(("scope", Value::String(scope)));
    }
    cookie::operation(env, name, fields)
}
fn cookies(env: &mut Environment, this: id, user: id, target: id) -> id {
    let result = if target == nil {
        operation(env, this, user, "get", [])
    } else {
        let location = location(env, this);
        let global = format!("store:{}:{}:-1", location.len(), location);
        let url = cookie::url(env, target);
        operation(
            env,
            this,
            user,
            "storeQuery",
            [
                ("url", url),
                ("global", Value::String(global)),
                ("includeDefault", Value::Boolean(location.is_empty())),
            ],
        )
    };
    cookie::list_result(env, result)
}
fn set(env: &mut Environment, this: id, user: id, values: id) {
    let count: NSUInteger = msg![env;values count];
    for i in 0..count {
        let value: id = msg![env;values objectAtIndex:i];
        let properties = cookie::properties(env, value);
        operation(env, this, user, "set", [("properties", properties)]);
    }
}
fn remove(env: &mut Environment, this: id, properties: Option<Value>) {
    let location = location(env, this);
    let mut fields = vec![
        (
            "scopePrefix",
            Value::String(format!("store:{}:{}:", location.len(), location)),
        ),
        ("includeDefault", Value::Boolean(location.is_empty())),
    ];
    let name = if let Some(properties) = properties {
        fields.push(("properties", properties));
        "removeMatching"
    } else {
        "clearAllScopes"
    };
    cookie::operation(env, name, fields);
}
pub(super) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation SSVCookieStorage:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Storage>::default(),&mut env.mem)}
+ (id)sharedStorage {
    let value=env.framework_state.private_media.cookie_storage.shared;
    if value!=nil{return value;}
    let value:id=msg![env;this new];env.framework_state.private_media.cookie_storage.shared=value;value
}
+ (id)sharedInstance {msg![env;this sharedStorage]}
- (id)initWithStorageLocation:(id)location {
    let copy:id=msg![env;location copy];let old=std::mem::replace(&mut env.objc.borrow_mut::<Storage>(this).location,copy);release(env,old);this
}
- (id)storageLocation {env.objc.borrow::<Storage>(this).location}
- (id)allCookiesForUserIdentifier:(id)user {cookies(env,this,user,nil)}
- (id)cookiesForURL:(id)target userIdentifier:(id)user {cookies(env,this,user,target)}
- (id)cookieHeadersForURL:(id)target userIdentifier:(id)user {
    let values=cookies(env,this,user,target);let count:NSUInteger=msg![env;values count];
    if count==0 {nil}else{msg_class![env;NSHTTPCookie requestHeaderFieldsWithCookies:values]}
}
- (())setCookies:(id)values forUserIdentifier:(id)user {set(env,this,user,values)}
- (())setCookiesForHTTPResponse:(id)response userIdentifier:(id)user {
    let headers:id=msg![env;response allHeaderFields];let target:id=msg![env;response URL];
    let values:id=msg_class![env;NSHTTPCookie cookiesWithResponseHeaderFields:headers forURL:target];set(env,this,user,values);
    for name in ["X-Apple-Set-User-Cookie","X-Apple-Set-Cookie"] {
        let key=ns_string::get_static_str(env,name);let header:id=msg![env;headers objectForKey:key];
        if header==nil {continue;}
        let copy:id=msg![env;headers mutableCopy];let key=ns_string::get_static_str(env,"Set-Cookie");()=msg![env;copy setObject:header forKey:key];
        let values:id=msg_class![env;NSHTTPCookie cookiesWithResponseHeaderFields:copy forURL:target];
        let global = -1i32;
        let owner:id=if name=="X-Apple-Set-Cookie" {msg_class![env;NSNumber numberWithInt:global]}else{user};
        set(env,this,owner,values);release(env,copy);
    }
}
- (())setCookiesFromCookieStorage:(id)source {
    let values:id=msg![env;source cookies];set(env,this,nil,values);
}
- (())removeCookiesWithProperties:(id)properties {
    if properties!=nil{let properties=cookie::properties_input(env,properties);remove(env,this,Some(properties));}
}
- (())removeAllCookies {remove(env,this,None);}
- (())synchronizeCookies {} // NSURLSession's ephemeral store commits mutations immediately.
- (())dealloc {let location=env.objc.borrow::<Storage>(this).location;release(env,location);env.objc.dealloc_object(this,&mut env.mem);}
@end
};
