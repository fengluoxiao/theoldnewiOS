/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! iTunesStore bag values preserve their object contract and real transport errors.
use crate::{
    mem::MutPtr,
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports,
        HostObject, NSZonePtr,
    },
    Environment,
};
#[derive(Default)]
struct Bag {
    dictionary: id,
    context: id,
    storefront: id,
    expires: f64,
    disk: bool,
}
impl HostObject for Bag {}
#[derive(Default)]
struct Cache {
    bags: Vec<id>,
}
impl HostObject for Cache {}
fn shared(env: &mut Environment) -> id {
    let existing = env.framework_state.private_media.itunes_store.bag_cache;
    if existing != nil {
        return existing;
    }
    let value: id = msg_class![env;ISURLBagCache new];
    env.framework_state.private_media.itunes_store.bag_cache = value;
    value
}
fn same_context(env: &mut Environment, a: id, b: id) -> bool {
    a == b || (a != nil && b != nil && msg![env;a isEqual:b])
}
fn lookup(env: &mut Environment, cache: id, context: id) -> id {
    let bags = env.objc.borrow::<Cache>(cache).bags.clone();
    for bag in bags {
        let stored = env.objc.borrow::<Bag>(bag).context;
        if same_context(env, stored, context) && msg![env;bag isValid] {
            return bag;
        }
    }
    nil
}
fn add(env: &mut Environment, cache: id, bag: id) {
    if bag == nil {
        return;
    }
    let context = env.objc.borrow::<Bag>(bag).context;
    retain(env, bag);
    let old = env.objc.borrow::<Cache>(cache).bags.clone();
    for item in old {
        let stored = env.objc.borrow::<Bag>(item).context;
        if same_context(env, stored, context) {
            env.objc
                .borrow_mut::<Cache>(cache)
                .bags
                .retain(|&x| x != item);
            release(env, item);
        }
    }
    env.objc.borrow_mut::<Cache>(cache).bags.push(bag);
}
pub(super) fn loaded(env: &mut Environment, context: id) -> (id, id) {
    let (dictionary, error) = super::store_services::load_context(env, context);
    if dictionary == nil || error != nil {
        return (nil, error);
    }
    let cache = shared(env);
    let previous = lookup(env, cache, context);
    if previous != nil {
        return (previous, nil);
    }
    let bag: id = msg_class![env;ISURLBag alloc];
    let bag: id = msg![env;bag initWithRawDictionary:dictionary];
    () = msg![env;bag setURLBagContext:context];
    let storefront = super::online_media::storefront(env);
    () = msg![env;bag setStoreFrontIdentifier:storefront];
    add(env, cache, bag);
    (autorelease(env, bag), nil)
}
pub(super) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation ISURLBag:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Bag>::default(),&mut env.mem)}
- (id)initWithRawDictionary:(id)dictionary {
    let copy:id=msg![env;dictionary copy];let old=std::mem::replace(&mut env.objc.borrow_mut::<Bag>(this).dictionary,copy);release(env,old);this
}
- (id)initWithURLBagContext:(id)context {()=msg![env;this setURLBagContext:context];this}
- (id)URLBagDictionary {env.objc.borrow::<Bag>(this).dictionary}
- (id)valueForKey:(id)key {let dictionary=env.objc.borrow::<Bag>(this).dictionary;msg![env;dictionary objectForKey:key]}
- (id)urlForKey:(id)key {let value:id=msg![env;this valueForKey:key];let class:id=msg_class![env;NSString class];let string:bool=msg![env;value isKindOfClass:class];if !string {nil}else{msg_class![env;NSURL URLWithString:value]}}
- (id)URLBagContext {env.objc.borrow::<Bag>(this).context}
- (())setURLBagContext:(id)context {let value:id=msg![env;context copy];let old=std::mem::replace(&mut env.objc.borrow_mut::<Bag>(this).context,value);release(env,old);}
- (id)storeFrontIdentifier {env.objc.borrow::<Bag>(this).storefront}
- (())setStoreFrontIdentifier:(id)value {let value:id=msg![env;value copy];let old=std::mem::replace(&mut env.objc.borrow_mut::<Bag>(this).storefront,value);release(env,old);}
- (f64)invalidationTime {env.objc.borrow::<Bag>(this).expires}
- (())setInvalidationTime:(f64)value {env.objc.borrow_mut::<Bag>(this).expires=value;}
- (bool)isValid {let h=env.objc.borrow::<Bag>(this);let(dictionary,expires)=(h.dictionary,h.expires);let now:f64=msg_class![env;NSDate timeIntervalSinceReferenceDate];dictionary!=nil && (expires==0.0 || expires>now)}
- (())setInvalidationTimeWithExprationInterval:(f64)interval {let now:f64=msg_class![env;NSDate timeIntervalSinceReferenceDate];env.objc.borrow_mut::<Bag>(this).expires=now+interval;}
- (bool)loadedFromDiskCache {env.objc.borrow::<Bag>(this).disk}
- (())setLoadedFromDiskCache:(bool)value {env.objc.borrow_mut::<Bag>(this).disk=value;}
+ (id)urlBagForContext:(id)context {let cache=shared(env);lookup(env,cache,context)}
+ (id)valueForKey:(id)key inBagContext:(id)context {let bag:id=msg![env;this urlBagForContext:context];msg![env;bag valueForKey:key]}
+ (id)urlForKey:(id)key inBagContext:(id)context {let bag:id=msg![env;this urlBagForContext:context];msg![env;bag urlForKey:key]}
- (bool)loadFromDictionary:(id)dictionary returningError:(MutPtr<id>)out {
    if !out.is_null(){env.mem.write(out,nil);}let _:id=msg![env;this initWithRawDictionary:dictionary];dictionary!=nil
}
- (())dealloc {let h=env.objc.borrow::<Bag>(this);let(a,b,c)=(h.dictionary,h.context,h.storefront);release(env,a);release(env,b);release(env,c);env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation ISURLBagCache:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Cache>::default(),&mut env.mem)}
+ (id)sharedCache {shared(env)}
- (id)URLBagForContext:(id)context {lookup(env,this,context)}
- (id)URLBagForContext:(id)context withOptions:(i32)_options {lookup(env,this,context)}
- (())addURLBag:(id)bag {add(env,this,bag);}
- (())invalidateURLBagForContext:(id)context {
    let values=env.objc.borrow::<Cache>(this).bags.clone();
    for bag in values {let stored=env.objc.borrow::<Bag>(bag).context;if same_context(env,stored,context){env.objc.borrow_mut::<Cache>(this).bags.retain(|&v|v!=bag);release(env,bag);}}
}
- (())invalidateAllURLBags {let values=std::mem::take(&mut env.objc.borrow_mut::<Cache>(this).bags);for bag in values {release(env,bag);}}
- (())dealloc {()=msg![env;this invalidateAllURLBags];env.objc.dealloc_object(this,&mut env.mem);}
@end
};
