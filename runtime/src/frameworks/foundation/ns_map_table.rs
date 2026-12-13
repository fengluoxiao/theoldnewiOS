/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Foundation object maps, with independent key/value ownership and identity.
use super::{
    ns_array,
    ns_enumerator::{fast_enumeration_helper, NSFastEnumerationState},
    NSUInteger,
};
use crate::{
    dyld::{export_c_func, FunctionExports},
    mem::MutPtr,
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, release, retain, weak, ClassExports,
        HostObject, NSZonePtr,
    },
    Environment,
};

const WEAK: u32 = 5;
const IDENTITY: u32 = 2 << 8;
const OPAQUE: u32 = 1 << 8;
const INTEGER: u32 = 5 << 8;
const COPY_IN: u32 = 1 << 16;
#[derive(Clone, Copy)]
enum Stored {
    Object(id),
    Unowned(id),
    Weak(MutPtr<id>),
}
impl Stored {
    fn create(env: &mut Environment, object: id, options: u32) -> Self {
        match options & 0xff {
            WEAK | 1 => {
                let slot = env.mem.alloc_and_write(nil);
                weak::objc_initWeak(env, slot, object);
                Self::Weak(slot)
            }
            2 => Self::Unowned(object),
            0 => {
                let owned = if options & COPY_IN != 0 {
                    msg![env; object copy]
                } else {
                    retain(env, object)
                };
                Self::Object(owned)
            }
            mode => panic!("Unsupported NSMapTable memory mode {mode}"),
        }
    }
    fn raw(self, env: &Environment) -> id {
        match self {
            Self::Object(o) | Self::Unowned(o) => o,
            Self::Weak(slot) => env.mem.read(slot),
        }
    }
    fn snapshot(self, env: &mut Environment) -> id {
        match self {
            Self::Object(o) => {
                retain(env, o);
                autorelease(env, o)
            }
            Self::Unowned(o) => o,
            Self::Weak(slot) => weak::objc_loadWeak(env, slot),
        }
    }
    fn destroy(self, env: &mut Environment) {
        match self {
            Self::Object(o) => release(env, o),
            Self::Unowned(_) => (),
            Self::Weak(slot) => {
                weak::objc_destroyWeak(env, slot);
                env.mem.free(slot.cast());
            }
        }
    }
}
#[derive(Default)]
struct MapTable {
    entries: Vec<(Stored, Stored)>,
    key_options: u32,
    value_options: u32,
    mutations: MutPtr<u32>,
}
impl HostObject for MapTable {}
fn changed(env: &mut Environment, table: id) {
    let counter = env.objc.borrow::<MapTable>(table).mutations;
    if !counter.is_null() {
        let value: u32 = env.mem.read(counter);
        env.mem.write(counter, value.wrapping_add(1));
    }
}

fn purge(env: &mut Environment, table: id) {
    let h = env.objc.borrow::<MapTable>(table);
    if ![h.key_options, h.value_options]
        .iter()
        .any(|v| matches!(v & 0xff, 1 | WEAK))
    {
        return;
    }
    let entries = env.objc.borrow::<MapTable>(table).entries.clone();
    let mut removed = Vec::new();
    let mut live = Vec::new();
    for (key, value) in entries {
        if key.raw(env) == nil || value.raw(env) == nil {
            removed.push((key, value));
        } else {
            live.push((key, value));
        }
    }
    env.objc.borrow_mut::<MapTable>(table).entries = live;
    if !removed.is_empty() {
        changed(env, table);
    }
    for (key, value) in removed {
        key.destroy(env);
        value.destroy(env);
    }
}
fn pairs(env: &mut Environment, table: id) -> Vec<(id, id)> {
    purge(env, table);
    let entries = env.objc.borrow::<MapTable>(table).entries.clone();
    entries
        .into_iter()
        .map(|(key, value)| (key.snapshot(env), value.snapshot(env)))
        .collect()
}
fn find(env: &mut Environment, table: id, key: id) -> Option<usize> {
    if key == nil {
        return None;
    }
    purge(env, table);
    let identity = matches!(env.objc.borrow::<MapTable>(table).key_options & 0xff00, OPAQUE | IDENTITY | INTEGER);
    let entries = env.objc.borrow::<MapTable>(table).entries.clone();
    entries.into_iter().position(|(candidate, _)| {
        let candidate = if identity {
            candidate.raw(env)
        } else {
            candidate.snapshot(env)
        };
        candidate == key || (!identity && msg![env; candidate isEqual:key])
    })
}
// Backing stores that track eviction order must use the retained key, not
// a possibly short-lived, equal lookup key supplied by the caller.
pub(super) fn stored_key(env: &mut Environment, table: id, key: id) -> id {
    let Some(i) = find(env, table, key) else {
        return nil;
    };
    env.objc.borrow::<MapTable>(table).entries[i].0.raw(env)
}

pub(crate) fn NSMapGet(env: &mut Environment, table: id, key: id) -> id {
    msg![env;table objectForKey:key]
}
pub(crate) fn NSMapInsert(env: &mut Environment, table: id, key: id, value: id) {
    () = msg![env;table setObject:value forKey:key];
}
pub(crate) fn NSMapRemove(env: &mut Environment, table: id, key: id) {
    () = msg![env;table removeObjectForKey:key];
}
pub(crate) fn NSResetMapTable(env: &mut Environment, table: id) {
    () = msg![env;table removeAllObjects];
}
pub(crate) fn NSCountMapTable(env: &mut Environment, table: id) -> NSUInteger {
    msg![env;table count]
}
pub(crate) fn NSMapMember(env: &mut Environment, table: id, key: id, original_key: MutPtr<id>, value: MutPtr<id>) -> bool {
    let Some(index) = find(env,table,key) else { return false; };
    let (k,v) = env.objc.borrow::<MapTable>(table).entries[index];
    if !original_key.is_null() { let k=k.snapshot(env);env.mem.write(original_key,k); }
    if !value.is_null() { let v=v.snapshot(env);env.mem.write(value,v); }
    true
}
pub(crate) fn NSMapInsertIfAbsent(env: &mut Environment, table: id, key: id, value: id) -> id {
    if let Some(index)=find(env,table,key) { let stored=env.objc.borrow::<MapTable>(table).entries[index].1;return stored.snapshot(env); }
    NSMapInsert(env,table,key,value);nil
}
pub(crate) fn NSMapInsertKnownAbsent(env: &mut Environment, table: id, key: id, value: id) {
    assert!(find(env,table,key).is_none(),"NSMapInsertKnownAbsent received an existing key");
    NSMapInsert(env,table,key,value);
}
pub(crate) fn NSFreeMapTable(env: &mut Environment, table: id) { release(env,table); }
pub(crate) fn NSCopyMapTableWithZone(env: &mut Environment, table: id, zone: NSZonePtr) -> id { msg![env;table copyWithZone:zone] }
pub(crate) fn NSAllMapTableKeys(env: &mut Environment, table: id) -> id { objects(env,table,true) }
pub(crate) fn NSAllMapTableValues(env: &mut Environment, table: id) -> id { objects(env,table,false) }
// iOS ARM32 Foundation uses {count, index, keysAndValues}, returned via
// the hidden structure-result pointer. The buffer contains all keys followed
// by all values; it owns only the buffer, never the pointed-to objects.
#[repr(C)]
#[derive(Clone, Copy, Debug)]
pub(crate) struct NSMapEnumerator {
    count: u32,
    index: u32,
    buffer: MutPtr<id>,
}
unsafe impl crate::mem::SafeRead for NSMapEnumerator {}
crate::abi::impl_GuestRet_for_large_struct!(NSMapEnumerator);
pub(crate) fn NSEnumerateMapTable(env: &mut Environment, table: id) -> NSMapEnumerator {
    let entries = pairs(env, table);
    let count = entries.len() as u32;
    let buffer = env.mem.alloc(count.checked_mul(8).unwrap()).cast::<id>();
    for (index, (key, value)) in entries.into_iter().enumerate() {
        env.mem.write(buffer + index as u32, key);
        env.mem.write(buffer + count + index as u32, value);
    }
    NSMapEnumerator { count, index: 0, buffer }
}
pub(crate) fn NSEndMapTableEnumeration(env: &mut Environment, state: MutPtr<NSMapEnumerator>) {
    let mut cursor = env.mem.read(state);
    if !cursor.buffer.is_null() { env.mem.free(cursor.buffer.cast()); }
    cursor.buffer = MutPtr::null();
    cursor.index = cursor.count;
    env.mem.write(state, cursor);
}
pub(crate) fn NSNextMapEnumeratorPair(env: &mut Environment, state: MutPtr<NSMapEnumerator>, key: MutPtr<id>, value: MutPtr<id>) -> bool {
    let mut cursor = env.mem.read(state);
    if cursor.index >= cursor.count {
        NSEndMapTableEnumeration(env, state);
        return false;
    }
    if !key.is_null() { let object = env.mem.read(cursor.buffer + cursor.index); env.mem.write(key, object); }
    if !value.is_null() { let object = env.mem.read(cursor.buffer + cursor.count + cursor.index); env.mem.write(value, object); }
    cursor.index += 1;
    env.mem.write(state, cursor);
    true
}
pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(NSMapGet(_, _)),
    export_c_func!(NSMapInsert(_, _, _)),
    export_c_func!(NSMapRemove(_, _)),
    export_c_func!(NSResetMapTable(_)),
    export_c_func!(NSCountMapTable(_)),
    export_c_func!(NSMapMember(_, _, _, _)),
    export_c_func!(NSMapInsertIfAbsent(_, _, _)),
    export_c_func!(NSMapInsertKnownAbsent(_, _, _)),
    export_c_func!(NSFreeMapTable(_)),
    export_c_func!(NSCopyMapTableWithZone(_, _)),
    export_c_func!(NSAllMapTableKeys(_)),
    export_c_func!(NSAllMapTableValues(_)),
    export_c_func!(NSEnumerateMapTable(_)),
    export_c_func!(NSNextMapEnumeratorPair(_, _, _)),
    export_c_func!(NSEndMapTableEnumeration(_)),
];

fn objects(env: &mut Environment, table: id, keys: bool) -> id {
    let values = pairs(env, table)
        .into_iter()
        .map(|(k, v)| if keys { k } else { v })
        .collect::<Vec<_>>();
    for &value in &values {
        retain(env, value);
    }
    let array = ns_array::from_vec(env, values);
    autorelease(env, array)
}
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation NSMapTable: NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {
    let mutations=env.mem.alloc_and_write(0u32);
    let host=Box::new(MapTable{mutations,..Default::default()});
    env.objc.alloc_object(this,host,&mut env.mem)
}
+ (id)mapTableWithKeyOptions:(NSUInteger)key valueOptions:(NSUInteger)value {
    let new: id = msg![env; this alloc];
    let new: id = msg![env; new initWithKeyOptions:key valueOptions:value capacity:0u32];
    autorelease(env,new)
}
+ (id)strongToStrongObjectsMapTable { msg![env; this mapTableWithKeyOptions:0u32 valueOptions:0u32] }
+ (id)weakToStrongObjectsMapTable { msg![env; this mapTableWithKeyOptions:5u32 valueOptions:0u32] }
+ (id)strongToWeakObjectsMapTable { msg![env; this mapTableWithKeyOptions:0u32 valueOptions:5u32] }
+ (id)weakToWeakObjectsMapTable { msg![env; this mapTableWithKeyOptions:5u32 valueOptions:5u32] }
- (id)init { msg![env; this initWithKeyOptions:0u32 valueOptions:0u32 capacity:0u32] }
- (id)initWithKeyOptions:(NSUInteger)key valueOptions:(NSUInteger)value capacity:(NSUInteger)_capacity {
    for options in [key,value] {
        assert!(matches!(options & 0xff, 0 | 1 | 2 | 5), "Unsupported NSMapTable memory options {options:#x}");
        assert!(matches!(options & 0xff00, 0 | OPAQUE | IDENTITY | INTEGER), "Unsupported NSMapTable personality {options:#x}");
    }
    let _: () = msg![env; this removeAllObjects];
    let host=env.objc.borrow_mut::<MapTable>(this);host.key_options=key;host.value_options=value;
    this
}
- (())dealloc {
    let _: () = msg![env; this removeAllObjects];
    let counter=env.objc.borrow::<MapTable>(this).mutations;
    env.mem.free(counter.cast());
    env.objc.dealloc_object(this,&mut env.mem)
}
- (NSUInteger)count { purge(env,this);env.objc.borrow::<MapTable>(this).entries.len() as u32 }
- (id)objectForKey:(id)key {
    let Some(index)=find(env,this,key) else {return nil;};
    let value=env.objc.borrow::<MapTable>(this).entries[index].1;
    value.snapshot(env)
}
- (())setObject:(id)value forKey:(id)key {
    if key==nil {return;}
    if value==nil { let _: ()=msg![env; this removeObjectForKey:key];return; }
    let index=find(env,this,key);
    let (key_options,value_options)={let host=env.objc.borrow::<MapTable>(this);(host.key_options,host.value_options)};
    let new_value=Stored::create(env,value,value_options);
    changed(env,this);
    if let Some(index)=index {
        let old=std::mem::replace(&mut env.objc.borrow_mut::<MapTable>(this).entries[index].1,new_value);
        old.destroy(env);
    } else {
        let new_key=Stored::create(env,key,key_options);
        env.objc.borrow_mut::<MapTable>(this).entries.push((new_key,new_value));
    }
}
- (())removeObjectForKey:(id)key {
    if let Some(index)=find(env,this,key) {
        let (key,value)=env.objc.borrow_mut::<MapTable>(this).entries.remove(index);
        changed(env,this);
        key.destroy(env);value.destroy(env);
    }
}
- (())removeAllObjects {
    let entries=std::mem::take(&mut env.objc.borrow_mut::<MapTable>(this).entries);
    if !entries.is_empty() {changed(env,this);}
    for (key,value) in entries {key.destroy(env);value.destroy(env);}
}
- (id)keyEnumerator { let array=objects(env,this,true);msg![env; array objectEnumerator] }
- (id)objectEnumerator { let array=objects(env,this,false);msg![env; array objectEnumerator] }
- (id)dictionaryRepresentation {
    let result: id=msg_class![env; NSDictionary dictionary];
    let mut host=super::ns_dictionary::DictionaryHostObject::default();
    for (key,value) in pairs(env,this) {host.insert(env,key,value,false);}
    *env.objc.borrow_mut::<super::ns_dictionary::DictionaryHostObject>(result)=host;
    result
}
- (id)copyWithZone:(NSZonePtr)_zone {
    let (key_options,value_options)={let host=env.objc.borrow::<MapTable>(this);(host.key_options,host.value_options)};
    let copy: id=msg_class![env; NSMapTable alloc];
    let copy: id=msg![env; copy initWithKeyOptions:key_options valueOptions:value_options capacity:0u32];
    for (key,value) in pairs(env,this) {let _: ()=msg![env; copy setObject:value forKey:key];}
    copy
}
- (NSUInteger)countByEnumeratingWithState:(MutPtr<NSFastEnumerationState>)state objects:(MutPtr<id>)stackbuf count:(NSUInteger)len {
    let keys=objects(env,this,true);
    let count: u32=msg![env; keys count];
    let result=fast_enumeration_helper(env,this,|env,index| if index<count {msg![env; keys objectAtIndex:index]} else {nil},state,stackbuf,len);
    let counter=env.objc.borrow::<MapTable>(this).mutations;
    let mut enumeration: NSFastEnumerationState=env.mem.read(state);
    enumeration.mutations_ptr=counter.cast();env.mem.write(state,enumeration);
    result
}
@end
};
