//! C-array dictionary exports keep key/value pairing and caller bounds.
use crate::frameworks::foundation::ns_string::from_rust_string;
use crate::{
    mem::MutPtr,
    objc::{id, msg, msg_class, nil, objc_classes, release, ClassExports, HostObject, NSZonePtr},
    Environment,
};
use std::sync::atomic::{AtomicU32, Ordering::SeqCst};
static SOURCE: AtomicU32 = AtomicU32::new(0);
#[derive(Default)]
struct PrimitiveSource;
impl HostObject for PrimitiveSource {}
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation OldNewiOSDictionarySource: NSDictionary
+ (id)allocWithZone:(NSZonePtr)_zone {
    env.objc.alloc_object(this,Box::new(PrimitiveSource),&mut env.mem)
}
- (u32)count {
    let source=id::from_bits(SOURCE.load(SeqCst));msg![env; source count]
}
- (id)keyEnumerator {
    let source=id::from_bits(SOURCE.load(SeqCst));msg![env; source keyEnumerator]
}
- (id)objectForKey:(id)key {
    let source=id::from_bits(SOURCE.load(SeqCst));msg![env; source objectForKey:key]
}
@end
};
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let dictionary: id = msg_class![env; NSMutableDictionary new];
    let keys: Vec<_> = (0..3)
        .map(|i| from_rust_string(env, format!("key{i}")))
        .collect();
    let values: Vec<id> = (0..3).map(|_| msg_class![env; NSObject new]).collect();
    for (&key, &value) in keys.iter().zip(&values) {
        () = msg![env; dictionary setObject:value forKey:key];
    }
    let immutable: id = msg![env; dictionary copy];
    let k = env.mem.alloc(20).cast::<id>();
    let v = env.mem.alloc(20).cast::<id>();
    let guard = id::from_bits(0x789abc);
    let null = MutPtr::<id>::null();
    for d in [dictionary, immutable] {
        for limit in [0u32, 1, 2, 3, 4] {
            for i in 0..5 {
                env.mem.write(k + i, guard);
                env.mem.write(v + i, guard);
            }
            let ko = k + 1;
            let vo = v + 1;
            () = msg![env; d getObjects:vo andKeys:ko count:limit];
            let written = limit.min(3);
            for i in 0..written {
                let key = env.mem.read(ko + i);
                let value = env.mem.read(vo + i);
                let expected: id = msg![env; d objectForKey:key];
                assert_eq!(value, expected);
            }
            assert_eq!(env.mem.read(k), guard);
            assert_eq!(env.mem.read(v), guard);
            assert_eq!(env.mem.read(ko + written), guard);
            assert_eq!(env.mem.read(vo + written), guard);
        }
        () = msg![env; d getObjects:v andKeys:null];
        () = msg![env; d getObjects:null andKeys:k];
        () = msg![env; d getObjects:null andKeys:null count:3u32];
        () = msg![env; d getObjects:v andKeys:k];
        for i in 0..3 {
            let key = env.mem.read(k + i);
            let actual: id = msg![env; d objectForKey:key];
            assert_eq!(env.mem.read(v + i), actual);
        }
    }
    let empty: id = msg_class![env; NSDictionary dictionary];
    () = msg![env; empty getObjects:null andKeys:null];
    let source: id = msg_class![env; NSMutableDictionary new];
    let value: id = msg_class![env; NSMutableArray new];
    let key = keys[0];
    let first = values[0];
    let second = values[1];
    () = msg![env; value addObject:first];
    () = msg![env; source setObject:value forKey:key];
    SOURCE.store(source.to_bits(), SeqCst);
    let primitive: id = msg_class![env; OldNewiOSDictionarySource alloc];
    let primitive: id = msg![env; primitive init];
    for class in ["NSDictionary", "NSMutableDictionary"] {
        let class = env.objc.get_known_class(class, &mut env.mem);
        for copy_items in [false, true] {
            let copy: id = msg![env; class alloc];
            let copy: id = msg![env; copy initWithDictionary:primitive copyItems:copy_items];
            assert_ne!(copy, nil);
            let found: id = msg![env; copy objectForKey:key];
            assert_eq!(found == value, !copy_items);
            let count: u32 = msg![env; found count];
            assert_eq!(count, 1);
            () = msg![env; value addObject:second];
            let count: u32 = msg![env; found count];
            assert_eq!(count, if copy_items { 1 } else { 2 });
            () = msg![env; value removeLastObject];
            release(env, copy);
        }
    }
    release(env, primitive);
    SOURCE.store(0, SeqCst);
    release(env, value);
    release(env, source);
    for object in keys
        .into_iter()
        .chain(values)
        .chain([dictionary, immutable])
    {
        release(env, object);
    }
    env.mem.free(k.cast());
    env.mem.free(v.cast());
    let first=crate::frameworks::foundation::ns_string::get_static_str(env,"first");let second=crate::frameworks::foundation::ns_string::get_static_str(env,"second");
    let set:id=msg_class![env;NSSet setWithObject:first];let mutable:id=msg![env;set mutableCopy];
    assert_ne!(mutable,nil);()=msg![env;mutable addObject:second];
    let copy:id=msg![env;mutable copy];let independent:id=msg![env;mutable mutableCopy];
    ()=msg![env;mutable removeObject:first];
    let sc:u32=msg![env;set count];let cc:u32=msg![env;copy count];let ic:u32=msg![env;independent count];
    assert_eq!((sc,cc,ic),(1,2,2));release(env,mutable);release(env,copy);release(env,independent);
    release(env, pool);
    *env.cpu.regs_mut() = regs;
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-DICTIONARY-EXPORTS-TEST] passed mutable/immutable pairing; zero/short/oversize counts; optional arrays; sentinel bounds; independent copyItems values and shallow-copy identity");
}
