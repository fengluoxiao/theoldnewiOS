//! Exercise real NSCoding objects, shared references, back edges and nil.
pub(crate) fn ci_verify_archive_graph(env: &mut Environment) {
    fn record(items: &[(&str, Value)]) -> Value {
        Value::Dictionary(items.iter().map(|(k, v)| (k.to_string(), v.clone())).collect())
    }
    fn uid(index: u64) -> Value { Value::Uid(Uid::new(index)) }
    fn class(name: &str) -> Value {
        record(&[("$classname", Value::String(name.into())),
                 ("$classes", Value::Array(vec![Value::String(name.into()), Value::String("NSObject".into())]))])
    }
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let plist = record(&[
        ("$version", Value::Integer(100000u64.into())),
        ("$archiver", Value::String("NSKeyedArchiver".into())),
        ("$top", record(&[("root", uid(1)), ("empty", uid(0)), ("missingData", uid(7))])),
        ("$objects", Value::Array(vec![
            Value::String("$null".into()),
            record(&[("$class", uid(4)), ("NS.objects", Value::Array(vec![uid(2), uid(2), uid(3)]))]),
            record(&[("$class", uid(5)), ("NS.objects", Value::Array(vec![uid(1)]))]),
            record(&[("$class", uid(6)), ("NS.data", Value::Data(vec![0, 127, 255]))]),
            class("NSArray"), class("NSMutableArray"), class("NSData"),
            record(&[("$class", uid(6))]),
        ])),
    ]);
    let mut encoded = Vec::new();
    plist.to_writer_binary(&mut encoded).unwrap();
    let bytes = env.mem.alloc(encoded.len() as u32);
    env.mem.bytes_at_mut(bytes.cast(), encoded.len() as u32).copy_from_slice(&encoded);
    let data: id = msg_class![env; NSData dataWithBytes:bytes length:(encoded.len() as u32)];
    env.mem.free(bytes);
    let decoder: id = msg_class![env; NSKeyedUnarchiver alloc];
    let decoder: id = msg![env; decoder initForReadingWithData:data];
    let root_key = get_static_str(env, "root");
    let root: id = msg![env; decoder decodeObjectForKey:root_key];
    let again: id = msg![env; decoder decodeObjectForKey:root_key];
    assert_eq!(root, again);
    let count: u32 = msg![env; root count];
    assert_eq!(count, 3);
    let child: id = msg![env; root objectAtIndex:0u32];
    let shared: id = msg![env; root objectAtIndex:1u32];
    assert_eq!(child, shared);
    let back: id = msg![env; child objectAtIndex:0u32];
    assert_eq!(back, root);
    let payload: id = msg![env; root objectAtIndex:2u32];
    let len: u32 = msg![env; payload length];
    let pointer: ConstVoidPtr = msg![env; payload bytes];
    assert_eq!(len, 3);
    assert_eq!(env.mem.bytes_at(pointer.cast(), len), &[0, 127, 255]);
    let key = get_static_str(env, "empty");
    let empty: id = msg![env; decoder decodeObjectForKey:key];
    assert_eq!(empty, nil);
    let key = get_static_str(env, "missingData");
    let empty: id = msg![env; decoder decodeObjectForKey:key];
    let len: u32 = msg![env; empty length];
    assert_eq!(len, 0);
    () = msg![env; child removeAllObjects]; // break the test's intentional retain cycle
    release(env, decoder);
    release(env, pool);
    *env.cpu.regs_mut() = regs;
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-ARCHIVE-GRAPH-TEST] passed nil sentinel, repeated identity, shared children, cyclic back edge and NSData payload/empty record");
}
