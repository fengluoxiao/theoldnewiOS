/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Counted membership retains canonical objects and enumerates distinct values.
use super::{
    ns_array,
    ns_enumerator::{fast_enumeration_helper, NSFastEnumerationState},
    NSUInteger,
};
use crate::{
    mem::{ConstPtr, MutPtr},
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports,
        HostObject, NSZonePtr,
    },
    Environment,
};
#[derive(Default)]
struct Counted {
    entries: Vec<(id, NSUInteger)>,
}
impl HostObject for Counted {}
fn find(env: &mut Environment, this: id, value: id) -> Option<(usize, id, NSUInteger)> {
    if value == nil {
        return None;
    }
    let entries = env.objc.borrow::<Counted>(this).entries.clone();
    for (index, (stored, count)) in entries.into_iter().enumerate() {
        if stored == value || msg![env;stored isEqual:value] {
            return Some((index, stored, count));
        }
    }
    None
}
fn add(env: &mut Environment, this: id, value: id, count: NSUInteger) {
    if value == nil || count == 0 {
        return;
    }
    if let Some((index, _, old)) = find(env, this, value) {
        env.objc.borrow_mut::<Counted>(this).entries[index].1 =
            old.checked_add(count).expect("NSCountedSet count overflow");
    } else {
        retain(env, value);
        env.objc
            .borrow_mut::<Counted>(this)
            .entries
            .push((value, count));
    }
}
fn clear(env: &mut Environment, this: id) {
    let entries = std::mem::take(&mut env.objc.borrow_mut::<Counted>(this).entries);
    for (value, _) in entries {
        release(env, value);
    }
}
fn array(env: &mut Environment, this: id) -> id {
    let entries: Vec<id> = env
        .objc
        .borrow::<Counted>(this)
        .entries
        .iter()
        .map(|&(value, _)| value)
        .collect();
    for &value in &entries {
        retain(env, value);
    }
    let result = ns_array::from_vec(env, entries);
    autorelease(env, result)
}
fn initialize_set(env: &mut Environment, this: id, other: id, copy_items: bool) -> id {
    let class: id = msg_class![env;NSCountedSet class];
    let counted: bool = msg![env;other isKindOfClass:class];
    let values: id = msg![env;other allObjects];
    retain(env, values);
    let length: NSUInteger = msg![env;values count];
    let mut snapshot = Vec::new();
    for index in 0..length {
        let value: id = msg![env;values objectAtIndex:index];
        let count = if counted {
            msg![env;other countForObject:value]
        } else {
            1
        };
        snapshot.push((value, count));
    }
    clear(env, this);
    for (value, count) in snapshot {
        let item = if copy_items {
            msg![env;value copy]
        } else {
            value
        };
        add(env, this, item, count);
        if copy_items {
            release(env, item);
        }
    }
    release(env, values);
    this
}
pub(super) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation NSCountedSet:NSMutableSet
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Counted>::default(),&mut env.mem)}
+ (id)setWithCapacity:(NSUInteger)capacity {let value:id=msg![env;this alloc];let value:id=msg![env;value initWithCapacity:capacity];autorelease(env,value)}
+ (id)setWithArray:(id)values {let value:id=msg![env;this alloc];let value:id=msg![env;value initWithArray:values];autorelease(env,value)}
+ (id)setWithSet:(id)values {let value:id=msg![env;this alloc];let value:id=msg![env;value initWithSet:values];autorelease(env,value)}
+ (id)setWithObject:(id)object {let value:id=msg![env;this alloc];let value:id=msg![env;value initWithObject:object];autorelease(env,value)}
+ (id)setWithObjects:(id)first,...args {let value:id=msg![env;this new];if first!=nil{add(env,value,first,1);let mut values=args.start();loop{let next:id=values.next(env);if next==nil{break;}add(env,value,next,1);}}autorelease(env,value)}
+ (id)setWithObjects:(ConstPtr<id>)objects count:(NSUInteger)count {let value:id=msg![env;this alloc];let value:id=msg![env;value initWithObjects:objects count:count];autorelease(env,value)}
- (id)initWithCapacity:(NSUInteger)_capacity {this}
- (id)initWithObject:(id)object {clear(env,this);add(env,this,object,1);this}
- (id)initWithObjects:(id)first,...args {clear(env,this);if first!=nil{add(env,this,first,1);let mut values=args.start();loop{let next:id=values.next(env);if next==nil{break;}add(env,this,next,1);}}this}
- (id)initWithObjects:(ConstPtr<id>)objects count:(NSUInteger)count {clear(env,this);for index in 0..count{let value=env.mem.read(objects+index);add(env,this,value,1);}this}
- (id)initWithArray:(id)values {retain(env,values);clear(env,this);let count:NSUInteger=msg![env;values count];for index in 0..count{let value:id=msg![env;values objectAtIndex:index];add(env,this,value,1);}release(env,values);this}
- (id)initWithSet:(id)other {initialize_set(env,this,other,false)}
- (id)initWithSet:(id)other copyItems:(bool)copies {initialize_set(env,this,other,copies)}
- (id)copyWithZone:(NSZonePtr)_zone {let value:id=msg_class![env;NSCountedSet alloc];initialize_set(env,value,this,false)}
- (id)mutableCopyWithZone:(NSZonePtr)_zone {let value:id=msg_class![env;NSCountedSet alloc];initialize_set(env,value,this,false)}
- (NSUInteger)count {env.objc.borrow::<Counted>(this).entries.len()as NSUInteger}
- (NSUInteger)countForObject:(id)value {find(env,this,value).map_or(0,|(_,_,count)|count)}
- (id)member:(id)value {find(env,this,value).map_or(nil,|(_,value,_)|value)}
- (id)allObjects {array(env,this)}
- (id)objectEnumerator {let values=array(env,this);msg![env;values objectEnumerator]}
- (id)anyObject {env.objc.borrow::<Counted>(this).entries.first().map_or(nil,|&(value,_)|value)}
- (())addObject:(id)value {add(env,this,value,1);}
- (())removeObject:(id)value {if let Some((index,stored,count))=find(env,this,value){if count==1{env.objc.borrow_mut::<Counted>(this).entries.remove(index);release(env,stored);}else{env.objc.borrow_mut::<Counted>(this).entries[index].1=count-1;}}}
- (())removeAllObjects {clear(env,this);}
- (())addObjectsFromArray:(id)values {let count:NSUInteger=msg![env;values count];for index in 0..count{let value:id=msg![env;values objectAtIndex:index];add(env,this,value,1);}}
- (NSUInteger)countByEnumeratingWithState:(MutPtr<NSFastEnumerationState>)state objects:(MutPtr<id>)buffer count:(NSUInteger)length {
    fast_enumeration_helper(env,this,|env,index|env.objc.borrow::<Counted>(this).entries.get(index as usize).map_or(nil,|&(value,_)|value),state,buffer,length)
}
- (())dealloc {clear(env,this);env.objc.dealloc_object(this,&mut env.mem);}
@end
};
