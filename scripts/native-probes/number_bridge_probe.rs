//! Native checks of toll-free numeric bridging including independent subclass storage.
use crate::{
    cpu::Cpu,
    frameworks::foundation::{ns_data::to_rust_slice, ns_string::from_rust_string},
    mem::{ConstVoidPtr, MutPtr, Ptr},
    objc::{id, msg, msg_class},
    Environment,
};

fn call(env: &mut Environment, name: &str, words: &[u32]) -> u32 {
    let function = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, name)
        .unwrap();
    for (i, &word) in words.iter().enumerate() {
        env.cpu.regs_mut()[i] = word;
    }
    function.call_without_pushing_stack_frame(env);
    env.cpu.regs()[0]
}

pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let decimal_string = from_rust_string(env, "12.75".into());
    let decimal: id = msg_class![env; NSDecimalNumber decimalNumberWithString:decimal_string];
    let encoding: ConstVoidPtr = msg![env; decimal objCType];
    assert_eq!(env.mem.bytes_at(encoding.cast(), 2), b"d\0");
    let float: id = msg_class![env; NSNumber numberWithFloat:(3.25f32)];
    let wide: id = msg_class![env; NSNumber numberWithUnsignedLongLong:(u64::MAX)];
    let int: id = msg_class![env; NSNumber numberWithInt:(-17i32)];
    for (number, kind, size, is_float) in [
        (decimal, 6, 8, 1),
        (float, 5, 4, 1),
        (wide, 4, 8, 0),
        (int, 3, 4, 0),
    ] {
        assert_eq!(call(env, "_CFNumberGetType", &[number.to_bits()]), kind);
        assert_eq!(call(env, "_CFNumberGetByteSize", &[number.to_bits()]), size);
        assert_eq!(
            call(env, "_CFNumberIsFloatType", &[number.to_bits()]),
            is_float
        );
    }
    let output = env.mem.alloc(16);
    env.mem.write(output.cast::<u64>(), 0xfeedfacefeedface);
    assert_eq!(
        call(
            env,
            "_CFNumberGetValue",
            &[decimal.to_bits(), 6, output.to_bits()]
        ),
        1
    );
    let converted_double: f64 = env.mem.read(output.cast());
    assert_eq!(converted_double, 12.75);
    assert_eq!(
        call(
            env,
            "_CFNumberGetValue",
            &[decimal.to_bits(), 3, output.to_bits()]
        ),
        0
    );
    let converted_integer: i32 = env.mem.read(output.cast());
    assert_eq!(converted_integer, 12);
    let equal: id = msg_class![env; NSNumber numberWithDouble:(12.75f64)];
    let forward: i32 = msg![env; decimal compare:equal];
    let reverse: i32 = msg![env; equal compare:decimal];
    assert_eq!((forward, reverse), (0, 0));
    let forward_equal: bool = msg![env; decimal isEqual:equal];
    let reverse_equal: bool = msg![env; equal isEqual:decimal];
    assert!(forward_equal && reverse_equal);
    let forward_hash: u32 = msg![env; decimal hash];
    let reverse_hash: u32 = msg![env; equal hash];
    assert_eq!(
        forward_hash, reverse_hash,
        "equal numeric subclasses must share a hash"
    );
    let _: () = msg![env; decimal getValue:output];
    let primitive_value: f64 = env.mem.read(output.cast());
    assert_eq!(primitive_value, 12.75);
    let dictionary: id = msg_class![env; NSMutableDictionary dictionary];
    let _: () = msg![env; dictionary setObject:wide forKey:equal];
    let found: id = msg![env; dictionary objectForKey:decimal];
    assert_eq!(
        found, wide,
        "dictionary lookup must cross NSNumber subclass representations"
    );
    let boolean: id = msg_class![env; NSNumber numberWithBool:true];
    let one: id = msg_class![env; NSNumber numberWithInt:(1i32)];
    let bool_hash: u32 = msg![env; boolean hash];
    let int_hash: u32 = msg![env; one hash];
    assert_eq!(bool_hash, int_hash);
    let array: id = msg_class![env; NSMutableArray array];
    for value in [decimal, wide, boolean] {
        let _: () = msg![env; array addObject:value];
    }
    let error: MutPtr<id> = Ptr::null();
    let data: id =
        msg_class![env; NSJSONSerialization dataWithJSONObject:array options:(0u32) error:error];
    let text = std::str::from_utf8(to_rust_slice(env, data)).unwrap();
    assert_eq!(text, "[12.75,18446744073709551615,true]");
    let plist_data: id = msg_class![env; NSPropertyListSerialization dataFromPropertyList:array format:(200u32) errorDescription:error];
    let plist =
        plist::Value::from_reader(std::io::Cursor::new(to_rust_slice(env, plist_data))).unwrap();
    let elements = plist.as_array().unwrap();
    assert_eq!(elements[0].as_real(), Some(12.75));
    assert_eq!(elements[1].as_unsigned_integer(), Some(u64::MAX));
    assert_eq!(elements[2].as_boolean(), Some(true));
    env.mem.free(output);
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    assert_ne!(env.cpu.regs()[Cpu::SP], 0);
    eprintln!("[CI-NUMBER-BRIDGE-TEST] native iOS27 decimal C type encoding, CFNumber type/size/float family, conversion exactness, symmetric mixed comparison and JSON preserve decimal and u64 values passed");
}
