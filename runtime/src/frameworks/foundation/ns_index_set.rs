/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Ordered index intervals, correct NSRange ABI and mutable-copy ownership.
use super::{NSInteger, NSRange, NSUInteger};
use crate::{
    abi::{CallFromHost, GuestFunction},
    mem::{ConstVoidPtr, MutPtr},
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, ClassExports, HostObject, NSZonePtr,
    },
    Environment,
};
const NOT_FOUND: u32 = i32::MAX as u32;
#[derive(Default)]
struct Set {
    ranges: Vec<(u32, u32)>,
}
impl HostObject for Set {}
fn range(r: NSRange) -> (u32, u32) {
    let end = r
        .location
        .checked_add(r.length)
        .expect("NSIndexSet range overflow");
    assert!(end <= NOT_FOUND, "NSIndexSet range includes NSNotFound");
    (r.location, end)
}
fn insert(ranges: &mut Vec<(u32, u32)>, a: u32, b: u32) {
    if a == b {
        return;
    }
    assert!(a < b && b <= NOT_FOUND);
    ranges.push((a, b));
    ranges.sort_unstable();
    let mut merged: Vec<(u32, u32)> = Vec::new();
    for &(a, b) in ranges.iter() {
        if let Some(last) = merged.last_mut() {
            if a <= last.1 {
                last.1 = last.1.max(b);
                continue;
            }
        }
        merged.push((a, b));
    }
    *ranges = merged;
}
fn remove(ranges: &mut Vec<(u32, u32)>, a: u32, b: u32) {
    if a >= b {
        return;
    }
    let mut result = Vec::new();
    for &(lo, hi) in ranges.iter() {
        if hi <= a || lo >= b {
            result.push((lo, hi));
            continue;
        }
        if lo < a {
            result.push((lo, a));
        }
        if hi > b {
            result.push((b, hi));
        }
    }
    *ranges = result;
}
fn copied(env: &mut Environment, this: id, mutable: bool) -> id {
    let ranges = env.objc.borrow::<Set>(this).ranges.clone();
    let class = env.objc.get_known_class(
        if mutable {
            "NSMutableIndexSet"
        } else {
            "NSIndexSet"
        },
        &mut env.mem,
    );
    env.objc
        .alloc_object(class, Box::new(Set { ranges }), &mut env.mem)
}
fn contains(env: &Environment, this: id, a: u32, b: u32) -> bool {
    a == b
        || env
            .objc
            .borrow::<Set>(this)
            .ranges
            .iter()
            .any(|&(lo, hi)| lo <= a && hi >= b)
}
fn enumerate(env: &mut Environment, this: id, options: u32, block: ConstVoidPtr) {
    if block.is_null() {
        return;
    }
    let invoke: u32 = env.mem.read(block.cast::<u32>() + 3);
    if invoke == 0 {
        return;
    }
    let ranges = env.objc.borrow::<Set>(this).ranges.clone();
    let stop = env.mem.alloc_and_write(0u8);
    let mut values: Box<dyn Iterator<Item = u32>> = if options & 2 != 0 {
        Box::new(ranges.into_iter().rev().flat_map(|(a, b)| (a..b).rev()))
    } else {
        Box::new(ranges.into_iter().flat_map(|(a, b)| a..b))
    };
    for index in &mut values {
        let _: () = GuestFunction::from_addr_with_thumb_bit(invoke)
            .call_from_host(env, (block, index, stop));
        if env.mem.read(stop) != 0 {
            break;
        }
    }
    env.mem.free(stop.cast());
}
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation NSIndexSet:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Set>::default(),&mut env.mem)}
+ (id)indexSet {let value:id=msg![env;this new];autorelease(env,value)}
+ (id)indexSetWithIndex:(NSUInteger)index {let value:id=msg![env;this alloc];let value:id=msg![env;value initWithIndex:index];autorelease(env,value)}
+ (id)indexSetWithIndexesInRange:(NSRange)r {let value:id=msg![env;this alloc];let value:id=msg![env;value initWithIndexesInRange:r];autorelease(env,value)}
- (id)init {this}
- (id)initWithIndex:(NSUInteger)index {assert!(index<NOT_FOUND);env.objc.borrow_mut::<Set>(this).ranges=vec![(index,index+1)];this}
- (id)initWithIndexesInRange:(NSRange)r {let(a,b)=range(r);let h=env.objc.borrow_mut::<Set>(this);h.ranges.clear();insert(&mut h.ranges,a,b);this}
- (id)initWithIndexSet:(id)other {let ranges=if other==nil{Vec::new()}else{env.objc.borrow::<Set>(other).ranges.clone()};env.objc.borrow_mut::<Set>(this).ranges=ranges;this}
- (NSUInteger)count {env.objc.borrow::<Set>(this).ranges.iter().map(|&(a,b)|b-a).sum()}
- (bool)containsIndex:(NSUInteger)index {index<NOT_FOUND && contains(env,this,index,index+1)}
- (bool)containsIndexesInRange:(NSRange)r {let(a,b)=range(r);contains(env,this,a,b)}
- (bool)containsIndexes:(id)other {if other==nil{return false;}let ranges=env.objc.borrow::<Set>(other).ranges.clone();ranges.into_iter().all(|(a,b)|contains(env,this,a,b))}
- (bool)intersectsIndexesInRange:(NSRange)r {let(a,b)=range(r);a<b && env.objc.borrow::<Set>(this).ranges.iter().any(|&(lo,hi)|lo<b && hi>a)}
- (NSUInteger)countOfIndexesInRange:(NSRange)r {let(a,b)=range(r);env.objc.borrow::<Set>(this).ranges.iter().map(|&(lo,hi)|hi.min(b).saturating_sub(lo.max(a))).sum()}
- (NSUInteger)firstIndex {env.objc.borrow::<Set>(this).ranges.first().map_or(NOT_FOUND,|p|p.0)}
- (NSUInteger)lastIndex {env.objc.borrow::<Set>(this).ranges.last().map_or(NOT_FOUND,|p|p.1-1)}
- (NSUInteger)indexGreaterThanOrEqualToIndex:(NSUInteger)index {env.objc.borrow::<Set>(this).ranges.iter().find(|&&(_,b)|b>index).map_or(NOT_FOUND,|&(a,_)|a.max(index))}
- (NSUInteger)indexLessThanOrEqualToIndex:(NSUInteger)index {env.objc.borrow::<Set>(this).ranges.iter().rev().find(|&&(a,_)|a<=index).map_or(NOT_FOUND,|&(_,b)|(b-1).min(index))}
- (NSUInteger)indexGreaterThanIndex:(NSUInteger)index {if index>=NOT_FOUND-1{NOT_FOUND}else{msg![env;this indexGreaterThanOrEqualToIndex:(index+1)]}}
- (NSUInteger)indexLessThanIndex:(NSUInteger)index {if index==0{NOT_FOUND}else{msg![env;this indexLessThanOrEqualToIndex:(index-1)]}}
- (NSUInteger)getIndexes:(MutPtr<NSUInteger>)buffer maxCount:(NSUInteger)maximum inIndexRange:(MutPtr<NSRange>)r {
    if maximum==0{return 0;}assert!(!buffer.is_null());
    let(a,b)=if r.is_null(){(0,NOT_FOUND)}else{range(env.mem.read(r))};
    let ranges=env.objc.borrow::<Set>(this).ranges.clone();let mut count=0;let mut next=b;
    'outer:for(lo,hi)in ranges {for index in lo.max(a)..hi.min(b) {env.mem.write(buffer+count,index);count+=1;next=index+1;if count==maximum{break 'outer;}}}
    if !r.is_null(){env.mem.write(r,NSRange{location:next,length:b.saturating_sub(next)});}count
}
- (())enumerateIndexesUsingBlock:(ConstVoidPtr)block {enumerate(env,this,0,block)}
- (())enumerateIndexesWithOptions:(NSUInteger)options usingBlock:(ConstVoidPtr)block {enumerate(env,this,options,block)}
- (id)copyWithZone:(NSZonePtr)_zone {copied(env,this,false)}
- (id)mutableCopyWithZone:(NSZonePtr)_zone {copied(env,this,true)}
- (bool)isEqualToIndexSet:(id)other {other!=nil && env.objc.borrow::<Set>(this).ranges==env.objc.borrow::<Set>(other).ranges}
- (bool)isEqual:(id)other {if other==this{return true;}if other==nil{return false;}let class=env.objc.get_known_class("NSIndexSet",&mut env.mem);let valid:bool=msg![env;other isKindOfClass:class];valid && msg![env;this isEqualToIndexSet:other]}
- (NSUInteger)hash {env.objc.borrow::<Set>(this).ranges.iter().fold(0u32,|h,&(a,b)|h.wrapping_mul(31).wrapping_add(a).wrapping_add(b))}
- (())dealloc {env.objc.dealloc_object(this,&mut env.mem)}
@end
@implementation NSMutableIndexSet:NSIndexSet
- (())addIndex:(NSUInteger)index {assert!(index<NOT_FOUND);insert(&mut env.objc.borrow_mut::<Set>(this).ranges,index,index+1)}
- (())addIndexesInRange:(NSRange)r {let(a,b)=range(r);insert(&mut env.objc.borrow_mut::<Set>(this).ranges,a,b)}
- (())addIndexes:(id)other {if other==nil{return;}let ranges=env.objc.borrow::<Set>(other).ranges.clone();for(a,b)in ranges{insert(&mut env.objc.borrow_mut::<Set>(this).ranges,a,b);}}
- (())removeIndex:(NSUInteger)index {if index<NOT_FOUND{remove(&mut env.objc.borrow_mut::<Set>(this).ranges,index,index+1)}}
- (())removeIndexesInRange:(NSRange)r {let(a,b)=range(r);remove(&mut env.objc.borrow_mut::<Set>(this).ranges,a,b)}
- (())removeIndexes:(id)other {if other==nil{return;}let ranges=env.objc.borrow::<Set>(other).ranges.clone();for(a,b)in ranges{remove(&mut env.objc.borrow_mut::<Set>(this).ranges,a,b);}}
- (())removeAllIndexes {env.objc.borrow_mut::<Set>(this).ranges.clear()}
- (())shiftIndexesStartingAtIndex:(NSUInteger)index by:(NSInteger)delta {
    let h=env.objc.borrow_mut::<Set>(this);
    if delta<0 {remove(&mut h.ranges,(index as i64+delta as i64).max(0)as u32,index);}
    let old=std::mem::take(&mut h.ranges);
    for(a,b)in old {
        if a<index {insert(&mut h.ranges,a,b.min(index));}
        if b>index {let lo=a.max(index) as i64+delta as i64;let hi=b as i64+delta as i64;assert!(hi<=NOT_FOUND as i64);if hi>0{insert(&mut h.ranges,lo.max(0)as u32,hi as u32);}}
    }
}
@end
};
