//! C-array dictionary exports keep key/value pairing and caller bounds.
use crate::frameworks::foundation::ns_string::from_rust_string;
use crate::{
    mem::MutPtr,
    objc::{id, msg, msg_class, nil, release},
    Environment,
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
    for object in keys
        .into_iter()
        .chain(values)
        .chain([dictionary, immutable])
    {
        release(env, object);
    }
    env.mem.free(k.cast());
    env.mem.free(v.cast());
    release(env, pool);
    *env.cpu.regs_mut() = regs;
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-DICTIONARY-EXPORTS-TEST] passed mutable/immutable pairing; zero/short/oversize counts; optional arrays; sentinel bounds");
}
