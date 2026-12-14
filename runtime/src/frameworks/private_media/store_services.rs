/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! StoreServices URL-bag contracts. No private store daemon/account privileges
//! are invented. An unavailable service must complete with NSError rather than
//! leave its caller's semaphore waiting for a callback that never arrives.
use crate::dyld::{export_c_func, FunctionExports};
use crate::frameworks::foundation::ns_string;
use crate::mem::{ConstVoidPtr, MutPtr};
use crate::objc::{
    autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports, HostObject,
    NSZonePtr,
};
use crate::{
    abi::{CallFromHost, GuestFunction},
    Environment,
};
use std::hash::{Hash, Hasher};

#[derive(Default)]
pub(super) struct State {
    bags: Vec<(id, id)>,
    sessions: [id; 2],
    replies: id,
}
#[derive(Default)]
struct ServiceReply {
    owner: id,
    block: ConstVoidPtr,
    with_error: bool,
}
impl HostObject for ServiceReply {}

fn reply_unavailable(env: &mut Environment, block: ConstVoidPtr, with_error: bool) {
    let address: u32 = env.mem.read(block.cast::<u32>() + 3);
    let invoke = GuestFunction::from_addr_with_thumb_bit(address);
    if with_error {
        let failure = error(env, false);
        let _: () = invoke.call_from_host(env, (block, false, failure));
    } else {
        let _: () = invoke.call_from_host(env, (block, false));
    }
}
pub(super) fn unavailable_reply(
    env: &mut Environment, owner: id, block: ConstVoidPtr, with_error: bool, wait: bool,
) {
    if block.is_null() {return;}
    let block = crate::libc::blocks::copy(env, block);
    if wait {
        reply_unavailable(env, block, with_error);
        crate::libc::blocks::release_block(env, block);
        return;
    }
    if env.framework_state.private_media.store_services.replies == nil {
        let queue: id = msg_class![env;NSOperationQueue new];
        () = msg![env;queue setMaxConcurrentOperationCount:1i32];
        env.framework_state.private_media.store_services.replies = queue;
    }
    retain(env, owner);
    let task: id = msg_class![env;_OldNewiOSServiceReply new];
    *env.objc.borrow_mut::<ServiceReply>(task) = ServiceReply {owner, block, with_error};
    let selector = env.objc.register_host_selector("execute:".into(), &mut env.mem);
    let operation: id = msg_class![env;NSInvocationOperation alloc];
    let operation: id = msg![env;operation initWithTarget:task selector:selector object:nil];
    let queue = env.framework_state.private_media.store_services.replies;
    () = msg![env;queue addOperation:operation];
    release(env, operation);
    release(env, task);
}
fn session(env: &mut Environment, class: id, index: usize) -> id {
    let existing = env.framework_state.private_media.store_services.sessions[index];
    if existing != nil {
        return existing;
    }
    let object: id = msg![env;class new];
    env.framework_state.private_media.store_services.sessions[index] = object;
    object
}
#[derive(Default)]
struct RequestProperties {
    request: id,
    retry_count: i32,
}
impl HostObject for RequestProperties {}
fn request(env: &Environment, this: id) -> id {
    env.objc.borrow::<RequestProperties>(this).request
}
#[derive(Default)]
struct Context {
    kind: i32,
    retries: i32,
    flags: u8,
    headers: id,
    user: id,
}
impl HostObject for Context {}
#[derive(Default)]
struct Bag {
    context: id,
    queue: id,
    generation: u64,
    dictionary: id,
    error: id,
    last_attempt: Option<std::time::Instant>,
    cached_at:f64,
    bundled_ui: bool,
}
// Extracted from the anonymous iOS URL bag (init.itunes.apple.com/bag.xml?ix=6).
// This is navigation metadata, not an account, entitlement or network response.
fn offline_ui(env: &mut Environment, context: id) -> id {
    if env.options.network_access || !env.fs.is_file(crate::fs::GuestPath::new("/Library/MusicUISupport/js/index.js")) {
        return nil;
    }
    let h = env.objc.borrow::<Context>(context);
    if h.kind != 0 || h.flags & 4 != 0 || h.user != nil {
        return nil;
    }
    // Use the same anonymous-only restriction as the persisted cache.
    let Some(key) = disk_key(env, context) else { return nil; };
    release(env, key);
    let bytes = include_bytes!("store_ui.plist");
    let Ok(value) = plist::Value::from_reader(std::io::Cursor::new(&bytes[..])) else {
        return nil;
    };
    crate::frameworks::foundation::ns_property_list_serialization::deserialize_plist(env, &value, 0)
}

fn restore_configuration(env: &mut Environment, this: id) {
    restore_disk_bag(env, this);
    let h = env.objc.borrow::<Bag>(this);
    let (context, cached_at, existing) = (h.context, h.cached_at, h.dictionary);
    if env.options.network_access { return; }
    let flags = env.objc.borrow::<Context>(context).flags;
    if existing != nil {
        let now: f64 = msg_class![env;NSDate timeIntervalSinceReferenceDate];
        if flags & 2 != 0 || (now >= cached_at && now - cached_at < 900.0) {
            return;
        }
    }
    install_ui_fallback(env, this, context);
}

fn install_ui_fallback(env: &mut Environment, this: id, context: id) -> id {
    let fallback = offline_ui(env, context);
    if fallback == nil { return nil; }
    let h = env.objc.borrow_mut::<Bag>(this);
    let previous = std::mem::replace(&mut h.dictionary, fallback);
    h.bundled_ui = true;
    h.cached_at = 0.0;
    release(env, previous);
    log!("[STORE-BAG] offline public navigation metadata; disk_cache_present={}", previous != nil);
    fallback
}
fn disk_key(env:&mut Environment,context:id)->Option<id>{
    let h=env.objc.borrow::<Context>(context);let(kind,headers,user)=(h.kind,h.headers,h.user);
    // Anonymous public configuration can be reused across launches. Private
    // identities and authenticated requests require their own account cache.
    if user!=nil{return None;}
    let keys:id=msg![env;headers allKeys];let count:u32=msg![env;keys count];let mut pairs=Vec::new();
    for n in 0..count {
        let key:id=msg![env;keys objectAtIndex:n];let name=ns_string::to_rust_string(env,key).to_ascii_lowercase();
        if matches!(name.as_str(),"authorization"|"proxy-authorization"|"cookie"){return None;}
        let value:id=msg![env;headers objectForKey:key];let text:id=msg![env;value description];
        pairs.push((name,ns_string::to_rust_string(env,text).into_owned()));
    }
    pairs.sort();let mut hash=std::collections::hash_map::DefaultHasher::new();(kind,pairs).hash(&mut hash);
    Some(ns_string::from_rust_string(env,format!("OldNewiOS.URLBag.v1.{:016x}",hash.finish())))
}
fn save_disk_bag(env:&mut Environment,context:id,dictionary:id,received:f64){
    let Some(key)=disk_key(env,context)else{return;};
    let record:id=msg_class![env;NSMutableDictionary dictionary];
    let field=ns_string::get_static_str(env,"dictionary");()=msg![env;record setObject:dictionary forKey:field];
    let field=ns_string::get_static_str(env,"received");let number:id=msg_class![env;NSNumber numberWithDouble:received];
    ()=msg![env;record setObject:number forKey:field];
    let defaults:id=msg_class![env;NSUserDefaults standardUserDefaults];()=msg![env;defaults setObject:record forKey:key];
    let _:bool=msg![env;defaults synchronize];release(env,key);
}
fn restore_disk_bag(env:&mut Environment,this:id){
    let context=env.objc.borrow::<Bag>(this).context;let Some(key)=disk_key(env,context)else{return;};
    let defaults:id=msg_class![env;NSUserDefaults standardUserDefaults];let record:id=msg![env;defaults objectForKey:key];release(env,key);
    let class:id=msg_class![env;NSDictionary class];let valid:bool=msg![env;record isKindOfClass:class];if !valid{return;}
    let field=ns_string::get_static_str(env,"dictionary");let dictionary:id=msg![env;record objectForKey:field];
    let valid:bool=msg![env;dictionary isKindOfClass:class];if !valid{return;}
    let field=ns_string::get_static_str(env,"received");let number:id=msg![env;record objectForKey:field];let received:f64=msg![env;number doubleValue];
    if !received.is_finite()||received<=0.0{return;}let copy:id=msg![env;dictionary copy];
    let h=env.objc.borrow_mut::<Bag>(this);let old=std::mem::replace(&mut h.dictionary,copy);h.cached_at=received;release(env,old);
    log!("[STORE-BAG] restored public configuration from sandbox cache");
}
fn invalidate_disk_bag(env:&mut Environment,context:id){
    if let Some(key)=disk_key(env,context){let defaults:id=msg_class![env;NSUserDefaults standardUserDefaults];
        ()=msg![env;defaults removeObjectForKey:key];let _:bool=msg![env;defaults synchronize];release(env,key);}
}
impl HostObject for Bag {}
#[derive(Default)]
struct Job {
    owner: id,
    block: ConstVoidPtr,
    key: id,
    generation: u64,
    plain: bool,
    trust: bool,
}
impl HostObject for Job {}

#[derive(Default)]
struct PlayActivityController {
    writing_style: u32,
    queue: id,
}
impl HostObject for PlayActivityController {}
#[derive(Default)]
struct PlayActivityJob {
    block: ConstVoidPtr,
    owner: id,
}
impl HostObject for PlayActivityJob {}

// StoreServices' recording completion takes one NSError (verified from the
// ARMv7 reference's empty-events block invoke). There is no host store daemon
// available to commit these records: complete asynchronously with a failure,
// rather than inventing a successful write or leaving a caller waiting.
fn schedule_play_activity_error(env: &mut Environment, this: id, block: ConstVoidPtr) {
    if block.is_null() {
        return;
    }
    let queue = env.objc.borrow::<PlayActivityController>(this).queue;
    let owned = crate::libc::blocks::copy(env, block);
    let job: id = msg_class![env;_OldNewiOSPlayActivityJob new];
    retain(env, this);
    *env.objc.borrow_mut::<PlayActivityJob>(job) = PlayActivityJob {
        block: owned,
        owner: this,
    };
    let selector = env
        .objc
        .register_host_selector("execute:".into(), &mut env.mem);
    let operation: id = msg_class![env;NSInvocationOperation alloc];
    let operation: id = msg![env;operation initWithTarget:job selector:selector object:nil];
    release(env, job);
    () = msg![env;queue addOperation:operation];
    release(env, operation);
}

pub(super) fn error(env: &mut Environment, cancelled: bool) -> id {
    let domain = ns_string::get_static_str(
        env,
        if cancelled {
            "NSURLErrorDomain"
        } else {
            "NSCocoaErrorDomain"
        },
    );
    let key = ns_string::get_static_str(env, "NSLocalizedDescription");
    let description = ns_string::get_static_str(
        env,
        if cancelled {
            "The request was cancelled."
        } else {
            "The store service is unavailable."
        },
    );
    let info: id = msg_class![env;NSDictionary dictionaryWithObject:description forKey:key];
    msg_class![env;NSError errorWithDomain:domain code:(if cancelled{-999i32}else{3328i32}) userInfo:info]
}
fn replace_object(env: &mut Environment, this: id, value: id, headers: bool) {
    let copied: id = msg![env;value copy];
    let host = env.objc.borrow_mut::<Context>(this);
    let field = if headers {
        &mut host.headers
    } else {
        &mut host.user
    };
    let old = std::mem::replace(field, copied);
    release(env, old);
}
fn same_object(env: &mut Environment, left: id, right: id) -> bool {
    left == right
        || (left != nil && right != nil && {
            let same: bool = msg![env;left isEqual:right];
            same
        })
}
fn copy_context(env: &mut Environment, this: id) -> id {
    let host = env.objc.borrow::<Context>(this);
    let (kind, retries, flags, headers, user) =
        (host.kind, host.retries, host.flags, host.headers, host.user);
    let result: id = msg_class![env;SSURLBagContext new];
    let host = env.objc.borrow_mut::<Context>(result);
    host.kind = kind;
    host.retries = retries;
    host.flags = flags;
    replace_object(env, result, headers, true);
    replace_object(env, result, user, false);
    result
}
fn contexts_equal(env: &mut Environment, this: id, other: id) -> bool {
    if this == other {
        return true;
    }
    if other == nil {
        return false;
    }
    let class = env.objc.get_known_class("SSURLBagContext", &mut env.mem);
    let valid: bool = msg![env;other isKindOfClass:class];
    if !valid {
        return false;
    }
    let a = env.objc.borrow::<Context>(this);
    let b = env.objc.borrow::<Context>(other);
    if (a.kind, a.retries, a.flags) != (b.kind, b.retries, b.flags) {
        return false;
    }
    let (a_headers, b_headers, a_user, b_user) = (a.headers, b.headers, a.user, b.user);
    same_object(env, a_headers, b_headers) && same_object(env, a_user, b_user)
}
fn context_hash(env: &mut Environment, this: id) -> u32 {
    let host = env.objc.borrow::<Context>(this);
    let (kind, retries, flags, headers, user) =
        (host.kind, host.retries, host.flags, host.headers, host.user);
    let h: u32 = msg![env;headers hash];
    let u: u32 = msg![env;user hash];
    let mut hash = std::collections::hash_map::DefaultHasher::new();
    (kind, retries, flags, h, u).hash(&mut hash);
    hash.finish() as u32
}
fn remember_bag(env: &mut Environment, context: id, bag: id) {
    let entries = env
        .framework_state
        .private_media
        .store_services
        .bags
        .clone();
    let old = entries
        .iter()
        .position(|&(key, _)| contexts_equal(env, key, context));
    let owned = if bag == nil {
        nil
    } else {
        copy_context(env, context)
    };
    retain(env, bag);
    let state = &mut env.framework_state.private_media.store_services;
    let removed = if let Some(index) = old {
        Some(state.bags.remove(index))
    } else if bag != nil && state.bags.len() >= 64 {
        Some(state.bags.remove(0))
    } else {
        None
    };
    if bag != nil {
        state.bags.push((owned, bag));
    }
    if let Some((key, bag)) = removed {
        release(env, key);
        release(env, bag);
    }
}
fn cached_bag(env: &mut Environment, context: id) -> id {
    let entries = env
        .framework_state
        .private_media
        .store_services
        .bags
        .clone();
    for (key, bag) in entries {
        if contexts_equal(env, key, context) {
            return bag;
        }
    }
    let bag: id = msg_class![env;SSURLBag alloc];
    let bag: id = msg![env;bag initWithURLBagContext:context];
    remember_bag(env, context, bag);
    autorelease(env, bag)
}
fn configuration_request(env: &mut Environment, context: id) -> id {
    let text = ns_string::get_static_str(env, "https://init.itunes.apple.com/bag.xml?ix=6");
    let url: id = msg_class![env;NSURL URLWithString:text];
    let request: id = msg_class![env;NSMutableURLRequest requestWithURL:url];
    let headers = if context == nil {
        nil
    } else {
        env.objc.borrow::<Context>(context).headers
    };
    if headers != nil {
        () = msg![env;request setAllHTTPHeaderFields:headers];
    }
    apply_store_headers(env, request);
    () = msg![env;request setTimeoutInterval:20.0f64];
    request
}

pub(super) fn apply_store_headers(env: &mut Environment, request: id) {
    for name in ["User-Agent", "X-Apple-Store-Front"] {
        let key = ns_string::get_static_str(env, name);
        let existing: id = msg![env;request valueForHTTPHeaderField:key];
        if existing != nil {
            continue;
        }
        let value = if name == "User-Agent" {
            super::online_media::user_agent(env, None, None)
        } else {
            super::online_media::storefront(env)
        };
        if value != nil {
            () = msg![env;request setValue:value forHTTPHeaderField:key];
        }
    }
}
pub(super) fn load_dictionary(env: &mut Environment, this: id) -> (id, id) {
    let h = env.objc.borrow::<Bag>(this);
    let bundled_ui = h.bundled_ui;
    let (context, generation, dictionary, last_error, last_attempt,cached_at) = (
        h.context,
        h.generation,
        h.dictionary,
        h.error,
        h.last_attempt,
        h.cached_at,
    );
    let now:f64=msg_class![env;NSDate timeIntervalSinceReferenceDate];
    let flags = env.objc.borrow::<Context>(context).flags;
    if dictionary != nil
        && flags & 4 == 0
        && (if bundled_ui { !env.options.network_access } else {
            flags & 2 != 0 || (cached_at>0.0&&now>=cached_at&&now-cached_at<900.0)
        })
    {
        return (dictionary, nil);
    }
    if !env.options.network_access && dictionary != nil && !bundled_ui && flags & 4 == 0 {
        // The in-memory cache can expire while a guest is in the background.
        let fallback = install_ui_fallback(env, this, context);
        if fallback != nil { return (fallback, nil); }
    }
    if flags & 8 != 0 {
        return (nil, error(env, false));
    }
    if last_error!=nil && last_attempt.is_some_and(|t| t.elapsed().as_secs() < 5) {
        return (nil, last_error);
    }
    let request = configuration_request(env, context);
    let (response, data, mut failure) =
        crate::frameworks::foundation::native_http::perform(env, request, nil);
    let mut dictionary = nil;
    if failure == nil {
        let status: i32 = msg![env;response statusCode];
        if status == 200 && data != nil {
            let bytes = crate::frameworks::foundation::ns_data::to_rust_slice(env, data).to_vec();
            if let Ok(value) = plist::Value::from_reader(std::io::Cursor::new(bytes)) {
                if let Some(values) = value.as_dictionary() {
                    log!(
                        "[STORE-BAG] received real configuration: keys={} legacy_music_tabs={}",
                        values.len(),
                        values.contains_key("musicTabs")
                    );
                    dictionary=crate::frameworks::foundation::ns_property_list_serialization::deserialize_plist(env,&value,0);
                }
            }
        }
        if dictionary == nil {
            failure = crate::frameworks::foundation::native_http::error(
                env,
                -1017,
                "The store returned no valid URL-bag dictionary.",
            );
        }
    }
    if env.objc.borrow::<Bag>(this).generation != generation {
        release(env, dictionary);
        return (nil, error(env, true));
    }
    if dictionary!=nil{save_disk_bag(env,context,dictionary,now);}
    retain(env, failure);
    let h = env.objc.borrow_mut::<Bag>(this);
    let previous_error=h.error;
    if dictionary!=nil{let old=std::mem::replace(&mut h.dictionary,dictionary);h.bundled_ui=false;h.cached_at=now;release(env,old);}
    let h=env.objc.borrow_mut::<Bag>(this);
    h.error = failure;
    h.last_attempt = Some(std::time::Instant::now());
    release(env, previous_error);
    (dictionary, failure)
}
pub(super) fn load_context(env: &mut Environment, context: id) -> (id, id) {
    let bag: id = msg_class![env;SSURLBag URLBagForContext:context];
    load_dictionary(env, bag)
}
fn deliver(env: &mut Environment, this: id) {
    let host = env.objc.borrow_mut::<Job>(this);
    let block = std::mem::take(&mut host.block);
    let (owner, generation, plain, key, trust) = (
        host.owner,
        host.generation,
        host.plain,
        host.key,
        host.trust,
    );
    if block.is_null() {
        return;
    }
    let invoke: u32 = env.mem.read(block.cast::<u32>() + 3);
    if invoke != 0 {
        let function = GuestFunction::from_addr_with_thumb_bit(invoke);
        if plain {
            let _: () = function.call_from_host(env, (block,));
        } else {
            let cancelled = env.objc.borrow::<Bag>(owner).generation != generation;
            let (value, failure) = if cancelled || trust {
                (nil, error(env, cancelled))
            } else {
                let (dictionary, failure) = load_dictionary(env, owner);
                let value = if dictionary != nil && key != nil {
                    msg![env;dictionary objectForKey:key]
                } else {
                    dictionary
                };
                (value, failure)
            };
            retain(env, value);
            retain(env, failure);
            let _: () = function.call_from_host(env, (block, value, failure));
            release(env, value);
            release(env, failure);
        }
    }
    crate::libc::blocks::release_block(env, block);
}
fn schedule(
    env: &mut Environment,
    this: id,
    block: ConstVoidPtr,
    key: id,
    plain: bool,
    synchronous: bool,
    trust: bool,
) {
    if block.is_null() {
        return;
    }
    let host = env.objc.borrow::<Bag>(this);
    let (queue, generation) = (host.queue, host.generation);
    let current: id = msg_class![env;NSOperationQueue currentQueue];
    if plain && synchronous && current == queue {
        let invoke: u32 = env.mem.read(block.cast::<u32>() + 3);
        if invoke != 0 {
            let _: () =
                GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env, (block,));
        }
        return;
    }
    let owned = crate::libc::blocks::copy(env, block);
    retain(env, this);
    retain(env, key);
    let job: id = msg_class![env;_OldNewiOSURLBagJob new];
    *env.objc.borrow_mut::<Job>(job) = Job {
        owner: this,
        block: owned,
        key,
        generation,
        plain,
        trust,
    };
    let selector = env
        .objc
        .register_host_selector("execute:".into(), &mut env.mem);
    let operation: id = msg_class![env;NSInvocationOperation alloc];
    let operation: id = msg![env;operation initWithTarget:job selector:selector object:nil];
    release(env, job);
    () = msg![env;queue addOperation:operation];
    if synchronous {
        () = msg![env;operation waitUntilFinished];
    }
    release(env, operation);
}
fn header(env: &mut Environment, this: id, field: id, value: Option<id>) -> id {
    if field == nil {
        return nil;
    }
    let field: id = msg![env;field lowercaseString];
    let host = env.objc.borrow::<Context>(this);
    let headers = host.headers;
    let headers = if let Some(value) = value {
        let mutable: id = if headers == nil {
            msg_class![env;NSMutableDictionary new]
        } else {
            msg![env;headers mutableCopy]
        };
        if value == nil {
            () = msg![env;mutable removeObjectForKey:field];
        } else {
            () = msg![env;mutable setObject:value forKey:field];
        }
        replace_object(env, this, mutable, true);
        release(env, mutable);
        env.objc.borrow::<Context>(this).headers
    } else {
        headers
    };
    msg![env;headers objectForKey:field]
}
fn set_headers(env: &mut Environment, this: id, headers: id) {
    if headers == nil {
        replace_object(env, this, nil, true);
        return;
    }
    let result: id = msg_class![env;NSMutableDictionary new];
    let keys: id = msg![env;headers allKeys];
    let count: u32 = msg![env;keys count];
    for i in 0..count {
        let key: id = msg![env;keys objectAtIndex:i];
        let value: id = msg![env;headers objectForKey:key];
        let lower: id = msg![env;key lowercaseString];
        () = msg![env;result setObject:value forKey:lower];
    }
    replace_object(env, this, result, true);
    release(env, result);
}
fn SSVDefaultUserAgent(env: &mut Environment, _context: id) -> id {
    let text = format!(
        "{}/{} (OldNewiOS)",
        env.bundle.bundle_identifier(),
        env.bundle.bundle_version()
    );
    let text = ns_string::from_rust_string(env, text);
    autorelease(env, text)
}
fn SSVStoreFrontIdentifierForAccount(env: &mut Environment, account: id) -> id {
    if account != nil
        && env
            .objc
            .object_has_method_named(&env.mem, account, "storeFrontIdentifier")
    {
        msg![env;account storeFrontIdentifier]
    } else {
        super::online_media::storefront(env)
    }
}
pub(super) const FUNCTIONS: FunctionExports = &[
    export_c_func!(SSVDefaultUserAgent(_)),
    export_c_func!(SSVStoreFrontIdentifierForAccount(_)),
];

pub(super) const CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation SSVFairPlaySAPSession:NSObject
    + (id)sharedDefaultSession {session(env,this,0)}
    + (id)sharedPrimeSession {session(env,this,1)}
    - (bool)primed {false}
    - (id)initWithSAPVersion:(i32)_version {this}
    - (id)initWithURLBag:(id)_bag {this}
    - (id)initWithURLBagDictionary:(id)_dictionary {this}
    - (id)initWithURLBag:(id)_bag SAPVersion:(i32)_version {this}
    - (id)initWithURLBagDictionary:(id)_dictionary SAPVersion:(i32)_version {this}
    - (())establishSessionWithCompletionBlock:(ConstVoidPtr)block {
        unavailable_reply(env,this,block,false,false);
    }
    - (())primeSessionWithCompletionBlock:(ConstVoidPtr)block {
        unavailable_reply(env,this,block,false,false);
    }
    @end
    @implementation _OldNewiOSServiceReply:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone {
        env.objc.alloc_object(this,Box::<ServiceReply>::default(),&mut env.mem)
    }
    - (())execute:(id)_argument {
        let h=env.objc.borrow::<ServiceReply>(this);
        let (block,with_error)=(h.block,h.with_error);
        reply_unavailable(env,block,with_error);
    }
    - (())dealloc {
        let h=env.objc.borrow::<ServiceReply>(this);
        let (block,owner)=(h.block,h.owner);
        if !block.is_null(){crate::libc::blocks::release_block(env,block);}
        release(env,owner);
        env.objc.dealloc_object(this,&mut env.mem);
    }
    @end
    @implementation SSRestrictions:NSObject
    + (())shouldDisplayExplicitRestrictionAlertOfType:(i32)_kind completionBlock:(ConstVoidPtr)block {
        // No managed profile service in the guest. Match the no-alert
        // branch (false, nil); this callback grants no playback rights.
        if !block.is_null() {
            let address:u32=env.mem.read(block.cast::<u32>()+3);
            if address!=0 {
                let _:()=GuestFunction::from_addr_with_thumb_bit(address).call_from_host(env,(block,false,nil));
            }
        }
    }
    @end
    @implementation SSURLRequestProperties:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<RequestProperties>::default(),&mut env.mem)}
    - (id)initWithURLRequest:(id)source {
        if source==nil {release(env,this);return nil;}
        let copy:id=msg![env;source mutableCopy];
        let old=std::mem::replace(&mut env.objc.borrow_mut::<RequestProperties>(this).request,copy);
        release(env,old);this
    }
    - (id)initWithURL:(id)url {
        let source:id=msg_class![env;NSURLRequest requestWithURL:url];
        msg![env;this initWithURLRequest:source]
    }
    - (id)URLRequest {let source=request(env,this);let copy:id=msg![env;source copy];autorelease(env,copy)}
    - (id)URL {let source=request(env,this);msg![env;source URL]}
    - (id)HTTPHeaders {let source=request(env,this);msg![env;source allHTTPHeaderFields]}
    - (id)HTTPMethod {let source=request(env,this);msg![env;source HTTPMethod]}
    - (id)HTTPBody {let source=request(env,this);msg![env;source HTTPBody]}
    - (u32)cachePolicy {let source=request(env,this);msg![env;source cachePolicy]}
    - (i32)allowedRetryCount {env.objc.borrow::<RequestProperties>(this).retry_count}
    - (id)copyWithZone:(NSZonePtr)_zone {
        let source=request(env,this);
        let copy:id=msg_class![env;SSURLRequestProperties alloc];
        let copy:id=msg![env;copy initWithURLRequest:source];
        let count=env.objc.borrow::<RequestProperties>(this).retry_count;
        if copy!=nil {env.objc.borrow_mut::<RequestProperties>(copy).retry_count=count;}
        copy
    }
    - (())dealloc {let source=request(env,this);release(env,source);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation SSMutableURLRequestProperties:SSURLRequestProperties
    - (())setValue:(id)value forHTTPHeaderField:(id)key {let source=request(env,this);()=msg![env;source setValue:value forHTTPHeaderField:key];}
    - (())setHTTPHeaders:(id)fields {let source=request(env,this);()=msg![env;source setAllHTTPHeaderFields:fields];}
    - (())setHTTPMethod:(id)method {let source=request(env,this);()=msg![env;source setHTTPMethod:method];}
    - (())setHTTPBody:(id)body {let source=request(env,this);()=msg![env;source setHTTPBody:body];}
    - (())setURL:(id)url {let source=request(env,this);()=msg![env;source setURL:url];}
    - (())setCachePolicy:(u32)policy {let source=request(env,this);()=msg![env;source setCachePolicy:policy];}
    - (())setAllowedRetryCount:(i32)count {env.objc.borrow_mut::<RequestProperties>(this).retry_count=count;}
    @end
    @implementation SSVPlayActivityController:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<PlayActivityController>::default(),&mut env.mem)}
    - (id)init{msg![env;this initWithWritingStyle:0u32]}
    - (id)initWithWritingStyle:(u32)style{
        let queue:id=msg_class![env;NSOperationQueue new];
        ()=msg![env;queue setMaxConcurrentOperationCount:1i32];
        let host=env.objc.borrow_mut::<PlayActivityController>(this);
        let old=std::mem::replace(&mut host.queue,queue);host.writing_style=style;
        release(env,old);this
    }
    - (u32)writingStyle{env.objc.borrow::<PlayActivityController>(this).writing_style}
    - (())recordPlayActivityEvents:(id)_events withCompletionHandler:(ConstVoidPtr)block{
        schedule_play_activity_error(env,this,block);
    }
    - (())dealloc{let queue=env.objc.borrow::<PlayActivityController>(this).queue;release(env,queue);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation _OldNewiOSPlayActivityJob:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<PlayActivityJob>::default(),&mut env.mem)}
    - (())execute:(id)_argument{
        let block=std::mem::take(&mut env.objc.borrow_mut::<PlayActivityJob>(this).block);
        if !block.is_null(){
            let invoke:u32=env.mem.read(block.cast::<u32>()+3);
            if invoke!=0{let failure=error(env,false);let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,failure));}
            crate::libc::blocks::release_block(env,block);
        }
    }
    - (())dealloc{let host=env.objc.borrow_mut::<PlayActivityJob>(this);let block=std::mem::take(&mut host.block);let owner=host.owner;if !block.is_null(){crate::libc::blocks::release_block(env,block);}release(env,owner);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation SSURLBagContext:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Context>::default(),&mut env.mem)}
    + (id)contextWithBagType:(i32)kind{let value:id=msg![env;this new];env.objc.borrow_mut::<Context>(value).kind=kind;autorelease(env,value)}
    - (i32)bagType{env.objc.borrow::<Context>(this).kind}
    - (())setBagType:(i32)value{env.objc.borrow_mut::<Context>(this).kind=value;}
    - (i32)allowedRetryCount{env.objc.borrow::<Context>(this).retries}
    - (())setAllowedRetryCount:(i32)value{env.objc.borrow_mut::<Context>(this).retries=value;}
    - (bool)allowsBootstrapCellularData{env.objc.borrow::<Context>(this).flags&1!=0}
    - (())setAllowsBootstrapCellularData:(bool)value{let h=env.objc.borrow_mut::<Context>(this);h.flags=(h.flags&!1)|u8::from(value);}
    - (bool)allowsExpiredBags{env.objc.borrow::<Context>(this).flags&2!=0}
    - (())setAllowsExpiredBags:(bool)value{let h=env.objc.borrow_mut::<Context>(this);h.flags=(h.flags&!2)|(u8::from(value)<<1);}
    - (bool)ignoresCaches{env.objc.borrow::<Context>(this).flags&4!=0}
    - (())setIgnoresCaches:(bool)value{let h=env.objc.borrow_mut::<Context>(this);h.flags=(h.flags&!4)|(u8::from(value)<<2);}
    - (bool)usesCachedBagsOnly{env.objc.borrow::<Context>(this).flags&8!=0}
    - (())setUsesCachedBagsOnly:(bool)value{let h=env.objc.borrow_mut::<Context>(this);h.flags=(h.flags&!8)|(u8::from(value)<<3);}
    - (id)allHTTPHeaders{env.objc.borrow::<Context>(this).headers}
    - (())setAllHTTPHeaders:(id)value{set_headers(env,this,value);}
    - (id)valueForHTTPHeaderField:(id)field{header(env,this,field,None)}
    - (())setValue:(id)value forHTTPHeaderField:(id)field{header(env,this,field,Some(value));}
    - (id)userIdentifier{env.objc.borrow::<Context>(this).user}
    - (())setUserIdentifier:(id)value{replace_object(env,this,value,false);}
    - (id)copyWithZone:(NSZonePtr)_zone{copy_context(env,this)}
    - (bool)isEqual:(id)other{contexts_equal(env,this,other)}
    - (u32)hash{context_hash(env,this)}
    - (id)cacheKey{let hash=context_hash(env,this);let text=ns_string::from_rust_string(env,format!("url-bag-{hash:08x}"));autorelease(env,text)}
    - (())dealloc{let h=env.objc.borrow::<Context>(this);let(a,b)=(h.headers,h.user);release(env,a);release(env,b);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation SSURLBag:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Bag>::default(),&mut env.mem)}
    + (id)URLBagForContext:(id)context{if context==nil{let c:id=msg_class![env;SSURLBagContext new];let bag=cached_bag(env,c);release(env,c);bag}else{cached_bag(env,context)}}
    + (())setURLBag:(id)bag forContext:(id)context{if context!=nil{remember_bag(env,context,bag);}}
    - (id)init{let context:id=msg_class![env;SSURLBagContext new];let result:id=msg![env;this initWithURLBagContext:context];release(env,context);result}
    - (id)initWithURLBagContext:(id)context{
        let context=if context==nil{msg_class![env;SSURLBagContext new]}else{copy_context(env,context)};
        let queue:id=msg_class![env;NSOperationQueue new];()=msg![env;queue setMaxConcurrentOperationCount:1i32];
        let h=env.objc.borrow_mut::<Bag>(this);let old=(h.context,h.queue,h.dictionary,h.error);h.context=context;h.queue=queue;
        h.dictionary=nil;h.error=nil;h.cached_at=0.0;h.last_attempt=None;h.generation=h.generation.wrapping_add(1);
        h.bundled_ui=false;
        release(env,old.0);release(env,old.1);release(env,old.2);release(env,old.3);restore_configuration(env,this);this
    }
    - (id)URLBagContext{env.objc.borrow::<Bag>(this).context}
    - (id)existingBagDictionary{env.objc.borrow::<Bag>(this).dictionary}
    - (id)valueForKey:(id)key error:(MutPtr<id>)out_error{let(dictionary,failure)=load_dictionary(env,this);if !out_error.is_null(){env.mem.write(out_error,failure);}msg![env;dictionary objectForKey:key]}
    - (())loadWithCompletionBlock:(ConstVoidPtr)block{schedule(env,this,block,nil,false,false,false);}
    - (())loadValueForKey:(id)key completionBlock:(ConstVoidPtr)block{schedule(env,this,block,key,false,false,false);}
    - (())getTrustForURL:(id)url completionBlock:(ConstVoidPtr)block{schedule(env,this,block,url,false,false,true);}
    - (())dispatchAsync:(ConstVoidPtr)block{schedule(env,this,block,nil,true,false,false);}
    - (())dispatchSync:(ConstVoidPtr)block{schedule(env,this,block,nil,true,true,false);}
    - (())invalidate{let context=env.objc.borrow::<Bag>(this).context;invalidate_disk_bag(env,context);let h=env.objc.borrow_mut::<Bag>(this);h.generation=h.generation.wrapping_add(1);h.last_attempt=None;h.cached_at=0.0;let(a,b)=(std::mem::replace(&mut h.dictionary,nil),std::mem::replace(&mut h.error,nil));release(env,a);release(env,b);}
    - (())dealloc{let h=env.objc.borrow::<Bag>(this);let(a,b,c,d)=(h.context,h.queue,h.dictionary,h.error);release(env,a);release(env,b);release(env,c);release(env,d);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation _OldNewiOSURLBagJob:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Job>::default(),&mut env.mem)}
    - (())execute:(id)_argument{deliver(env,this);}
    - (())dealloc{let h=env.objc.borrow_mut::<Job>(this);let block=std::mem::take(&mut h.block);let(owner,key)=(h.owner,h.key);if !block.is_null(){crate::libc::blocks::release_block(env,block);}release(env,owner);release(env,key);env.objc.dealloc_object(this,&mut env.mem);}
    @end
};
