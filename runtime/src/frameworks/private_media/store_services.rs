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
}
impl HostObject for Bag {}
#[derive(Default)]
struct Job {
    owner: id,
    block: ConstVoidPtr,
    key: id,
    generation: u64,
    plain: bool,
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
fn deliver(env: &mut Environment, this: id) {
    let host = env.objc.borrow_mut::<Job>(this);
    let block = std::mem::take(&mut host.block);
    let (owner, generation, plain) = (host.owner, host.generation, host.plain);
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
            let failure = error(env, cancelled);
            let _: () = function.call_from_host(env, (block, nil, failure));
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
pub(super) const FUNCTIONS: FunctionExports = &[export_c_func!(SSVDefaultUserAgent(_))];

pub(super) const CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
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
        let h=env.objc.borrow_mut::<Bag>(this);let old=(h.context,h.queue);h.context=context;h.queue=queue;
        release(env,old.0);release(env,old.1);this
    }
    - (id)URLBagContext{env.objc.borrow::<Bag>(this).context}
    - (id)existingBagDictionary{nil}
    - (id)valueForKey:(id)_key error:(MutPtr<id>)out_error{if !out_error.is_null(){let failure=error(env,false);env.mem.write(out_error,failure);}nil}
    - (())loadWithCompletionBlock:(ConstVoidPtr)block{schedule(env,this,block,nil,false,false);}
    - (())loadValueForKey:(id)key completionBlock:(ConstVoidPtr)block{schedule(env,this,block,key,false,false);}
    - (())getTrustForURL:(id)url completionBlock:(ConstVoidPtr)block{schedule(env,this,block,url,false,false);}
    - (())dispatchAsync:(ConstVoidPtr)block{schedule(env,this,block,nil,true,false);}
    - (())dispatchSync:(ConstVoidPtr)block{schedule(env,this,block,nil,true,true);}
    - (())invalidate{let h=env.objc.borrow_mut::<Bag>(this);h.generation=h.generation.wrapping_add(1);}
    - (())dealloc{let h=env.objc.borrow::<Bag>(this);let(a,b)=(h.context,h.queue);release(env,a);release(env,b);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation _OldNewiOSURLBagJob:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Job>::default(),&mut env.mem)}
    - (())execute:(id)_argument{deliver(env,this);}
    - (())dealloc{let h=env.objc.borrow_mut::<Job>(this);let block=std::mem::take(&mut h.block);let(owner,key)=(h.owner,h.key);if !block.is_null(){crate::libc::blocks::release_block(env,block);}release(env,owner);release(env,key);env.objc.dealloc_object(this,&mut env.mem);}
    @end
};
