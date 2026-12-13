//! Public NSMapTable contracts, including actual zeroing weak object lifetimes.
use crate::frameworks::foundation::ns_string::from_rust_string;
use crate::{
    mem::MutPtr,
    objc::{id, msg, msg_class, nil, release, weak},
    Environment,
};

fn make(env: &mut Environment, key: u32, value: u32) -> id {
    let map: id = msg_class![env; NSMapTable alloc];
    msg![env; map initWithKeyOptions:key valueOptions:value capacity:4u32]
}
fn observer(env: &mut Environment, object: id) -> MutPtr<id> {
    let slot = env.mem.alloc_and_write(nil);
    weak::objc_initWeak(env, slot, object);
    slot
}
fn free_observer(env: &mut Environment, slot: MutPtr<id>) {
    weak::objc_destroyWeak(env, slot);
    env.mem.free(slot.cast());
}
pub(crate) fn run(env: &mut Environment) {
    extern "C" { fn oldnewios_ci_scalar_maps()->i32; }
    let oracle=env.on_parent_stack_in_coroutine(|_,_|unsafe{oldnewios_ci_scalar_maps()});
    assert_eq!(oracle,0,"actual iOS27 scalar-pointer map contract stage {}",oracle);
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let key_a = from_rust_string(env, "equal map keys".into());
    let key_b = from_rust_string(env, "equal map keys".into());
    assert_ne!(key_a, key_b);
    let first: id = msg_class![env; NSObject new];
    let second: id = msg_class![env; NSObject new];
    let map = make(env, 0, 0);
    let _: () = msg![env; map setObject:first forKey:key_a];
    let found: id = msg![env; map objectForKey:key_b];
    assert_eq!(found, first);
    let _: () = msg![env; map setObject:second forKey:key_b];
    let count: u32 = msg![env; map count];
    assert_eq!(count, 1);
    let found: id = msg![env; map objectForKey:key_a];
    assert_eq!(found, second);
    let _: () = msg![env; map setObject:nil forKey:key_a];
    let count: u32 = msg![env; map count];
    assert_eq!(count, 0);

    use crate::frameworks::foundation::ns_map_table::*;
    NSMapInsert(env, map, key_a, first);
    assert_eq!(NSMapGet(env, map, key_b), first);
    NSMapRemove(env, map, key_b);
    assert_eq!(NSCountMapTable(env, map), 0);
    NSMapInsert(env, map, key_a, second);
    let original_key=env.mem.alloc_and_write(nil);let original_value=env.mem.alloc_and_write(nil);
    assert_eq!(NSMapInsertIfAbsent(env,map,key_b,first),second);
    assert!(NSMapMember(env,map,key_b,original_key,original_value));
    assert_eq!((env.mem.read(original_key),env.mem.read(original_value)),(key_a,second));
    let keys=NSAllMapTableKeys(env,map);let values=NSAllMapTableValues(env,map);
    let k:id=msg![env;keys firstObject];let v:id=msg![env;values firstObject];assert_eq!((k,v),(key_a,second));
    let copied=NSCopyMapTableWithZone(env,map,crate::mem::Ptr::null());
    NSMapRemove(env,map,key_a);assert_eq!(NSMapGet(env,copied,key_a),second);NSFreeMapTable(env,copied);
    NSMapInsertKnownAbsent(env,map,key_a,second);
    env.mem.free(original_key.cast());env.mem.free(original_value.cast());
    NSResetMapTable(env, map);
    assert_eq!(NSMapGet(env, map, key_a), nil);

    let cache: id = msg_class![env;NSCache new];
    let noncopying: id = msg_class![env;NSObject new];
    () = msg![env;cache setTotalCostLimit:4u32];
    () = msg![env;cache setObject:first forKey:key_a cost:3u32];
    () = msg![env;cache setObject:second forKey:key_b cost:1u32];
    () = msg![env;cache setObject:first forKey:noncopying cost:3u32];
    let a: id = msg![env;cache objectForKey:key_a];
    let b: id = msg![env;cache objectForKey:noncopying];
    assert_eq!((a, b), (second, first));
    () = msg![env;cache removeObjectForKey:key_b];
    () = msg![env;cache setObject:second forKey:key_a cost:1u32];
    let b: id = msg![env;cache objectForKey:noncopying];
    assert_eq!(b, first);
    release(env, noncopying);
    release(env, cache);

    let identity = make(env, 0x200, 0);
    let _: () = msg![env; identity setObject:first forKey:key_a];
    let found: id = msg![env; identity objectForKey:key_b];
    assert_eq!(found, nil);
    let _: () = msg![env; identity setObject:second forKey:key_b];
    let count: u32 = msg![env; identity count];
    assert_eq!(count, 2);
    let enumerator: id = msg![env; identity keyEnumerator];
    let item: id = msg![env; enumerator nextObject];
    assert_ne!(item, nil);
    let all: id = msg![env; enumerator allObjects];
    let count: u32 = msg![env; all count];
    assert_eq!(count, 1);
    let empty: id = msg![env; enumerator allObjects];
    let count: u32 = msg![env; empty count];
    assert_eq!(count, 0);
    let copy: id = msg![env; identity copy];
    let count: u32 = msg![env; copy count];
    assert_eq!(count, 2);
    release(env, copy);
    let opaque = make(env, 0x202, 0x202);
    let raw_key: id = crate::mem::Ptr::from_bits(0x12340);
    let raw_value: id = crate::mem::Ptr::from_bits(0x56780);
    let _: () = msg![env; opaque setObject:raw_value forKey:raw_key];
    let found: id = msg![env; opaque objectForKey:raw_key];
    assert_eq!(found, raw_value);
    let _: () = msg![env; opaque removeAllObjects];
    release(env, opaque);
    for options in [0x102u32,0x502] {
        let scalar=make(env,options,0);
        let keys=[1u32,0x7fff_ffff,0x8000_0000,0xffff_ffff];
        for bits in keys {let key:id=crate::mem::Ptr::from_bits(bits);NSMapInsert(env,scalar,key,first);}
        assert_eq!(NSCountMapTable(env,scalar),4);
        for bits in keys {let key:id=crate::mem::Ptr::from_bits(bits);assert_eq!(NSMapGet(env,scalar,key),first);}
        let key:id=crate::mem::Ptr::from_bits(keys[0]);
        NSMapInsert(env,scalar,key,second);
        let copied:id=msg![env;scalar copy];assert_eq!(NSMapGet(env,copied,key),second);
        NSMapRemove(env,scalar,key);assert_eq!(NSMapGet(env,scalar,key),nil);
        assert_eq!(NSCountMapTable(env,copied),4);
        release(env,copied);release(env,scalar);
    }
    let raw=make(env,0x502,0x502);
    let key:id=crate::mem::Ptr::from_bits(1);let value:id=crate::mem::Ptr::from_bits(0x8765_4321);
    NSMapInsert(env,raw,key,value);assert_eq!(NSMapGet(env,raw,key),value);
    let key2:id=crate::mem::Ptr::from_bits(0xffff_ffff);let value2:id=crate::mem::Ptr::from_bits(0xabcd_ef01);
    NSMapInsert(env,raw,key2,value2);
    let function=crate::dyld::search_host_dylibs(|d|d.function_exports,"_NSEnumerateMapTable").unwrap();
    assert_eq!(std::mem::size_of::<NSMapEnumerator>(),12);
    let guarded=env.mem.alloc(20).cast::<u32>();
    env.mem.write(guarded,0x1234_5678u32);env.mem.write(guarded+4,0x8765_4321u32);
    let cursor=(guarded+1).cast::<NSMapEnumerator>();
    env.cpu.regs_mut()[0]=cursor.to_bits();env.cpu.regs_mut()[1]=raw.to_bits();
    function.1.call_from_guest(env);
    assert_eq!(env.mem.read(guarded),0x1234_5678u32);assert_eq!(env.mem.read(guarded+4),0x8765_4321u32);
    let out_key=env.mem.alloc_and_write(nil);let out_value=env.mem.alloc_and_write(nil);
    NSMapRemove(env,raw,key);
    let mut seen=Vec::new();
    while NSNextMapEnumeratorPair(env,cursor,out_key,out_value){seen.push((env.mem.read(out_key),env.mem.read(out_value)));}
    assert_eq!(seen,vec![(key,value),(key2,value2)]);
    NSEndMapTableEnumeration(env,cursor);NSEndMapTableEnumeration(env,cursor);
    let next=NSEnumerateMapTable(env,raw);env.mem.write(cursor,next);
    assert!(NSNextMapEnumeratorPair(env,cursor,MutPtr::null(),MutPtr::null()));
    NSEndMapTableEnumeration(env,cursor);
    assert!(!NSNextMapEnumeratorPair(env,cursor,MutPtr::null(),MutPtr::null()));
    NSResetMapTable(env,raw);let next=NSEnumerateMapTable(env,raw);env.mem.write(cursor,next);
    assert!(!NSNextMapEnumeratorPair(env,cursor,out_key,out_value));NSEndMapTableEnumeration(env,cursor);
    for pointer in [guarded.cast(),out_key.cast(),out_value.cast()]{env.mem.free(pointer);}
    release(env,raw);
    let state = env.mem.alloc_and_write(
        crate::frameworks::foundation::ns_enumerator::NSFastEnumerationState {
            state: 0,
            items_ptr: crate::mem::Ptr::null(),
            mutations_ptr: crate::mem::Ptr::null(),
            extra: [0; 5],
        },
    );
    let buffer = env.mem.alloc(8).cast::<id>();
    let count: u32 =
        msg![env; identity countByEnumeratingWithState:state objects:buffer count:1u32];
    assert_eq!(count, 1);
    let enumeration: crate::frameworks::foundation::ns_enumerator::NSFastEnumerationState =
        env.mem.read(state);
    let counter = enumeration.mutations_ptr.cast::<u32>();
    let before: u32 = env.mem.read(counter);
    let _: () = msg![env; identity removeObjectForKey:key_a];
    let after: u32 = env.mem.read(counter);
    assert_ne!(
        before, after,
        "fast enumeration must expose a real mutation counter"
    );
    env.mem.free(state.cast());
    env.mem.free(buffer.cast());

    let lifetime = make(env, 0x200, 0);
    let key: id = msg_class![env; NSObject new];
    let value: id = msg_class![env; NSObject new];
    let key_slot = observer(env, key);
    let value_slot = observer(env, value);
    let _: () = msg![env; lifetime setObject:value forKey:key];
    release(env, key);
    release(env, value);
    assert_ne!(env.mem.read(key_slot), nil);
    assert_ne!(env.mem.read(value_slot), nil);
    let _: () = msg![env; lifetime removeAllObjects];
    assert_eq!(env.mem.read(key_slot), nil);
    assert_eq!(env.mem.read(value_slot), nil);
    free_observer(env, key_slot);
    free_observer(env, value_slot);
    release(env, lifetime);

    for (key_options, value_options) in [(5u32, 0u32), (0u32, 5u32), (5u32, 5u32)] {
        let table = make(env, key_options, value_options);
        let key: id = msg_class![env; NSObject new];
        let value: id = msg_class![env; NSObject new];
        let key_slot = observer(env, key);
        let value_slot = observer(env, value);
        let _: () = msg![env; table setObject:value forKey:key];
        if key_options == 5 {
            release(env, key);
        }
        if value_options == 5 {
            release(env, value);
        }
        let count: u32 = msg![env; table count];
        assert_eq!(count, 0);
        if key_options != 5 {
            release(env, key);
        }
        if value_options != 5 {
            release(env, value);
        }
        assert_eq!(env.mem.read(key_slot), nil);
        assert_eq!(env.mem.read(value_slot), nil);
        free_observer(env, key_slot);
        free_observer(env, value_slot);
        release(env, table);
    }
    let original = from_rust_string(env, "copied key".into());
    let mutable: id = msg_class![env; NSMutableString stringWithString:original];
    let copy_keys = make(env, 1 << 16, 0);
    let _: () = msg![env; copy_keys setObject:first forKey:mutable];
    let suffix = from_rust_string(env, " changed".into());
    let _: () = msg![env; mutable appendString:suffix];
    let found: id = msg![env; copy_keys objectForKey:original];
    assert_eq!(found, first);
    let dictionary: id = msg![env; copy_keys dictionaryRepresentation];
    let found: id = msg![env; dictionary objectForKey:original];
    assert_eq!(found, first);
    for owned in [
        map, identity, copy_keys, key_a, key_b, original, suffix, first, second,
    ] {
        release(env, owned);
    }
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-MAP-TABLE-TEST] native iOS27 value/identity keys, replacement/removal, copy-in, enumeration/copy, dictionary representation, strong lifetime and all three zeroing-weak ownership combinations passed");
}
