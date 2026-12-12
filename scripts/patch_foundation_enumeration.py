"""Foundation predicate search methods use the caller's real ARM32 block."""


def apply(root, replace_once):
    path = root/'src/frameworks/foundation/ns_array.rs'
    replace_once(path, '- (NSUInteger)indexOfObject:(id)object {', '''- (NSUInteger)indexOfObjectPassingTest:(MutVoidPtr)block {
    msg![env;this indexOfObjectWithOptions:0u32 passingTest:block]
}
- (NSUInteger)indexOfObjectWithOptions:(NSUInteger)options passingTest:(MutVoidPtr)block {
    assert!(!block.is_null(), "NSArray predicate must not be nil");
    let invoke:u32=env.mem.read(MutPtr::<u32>::from_bits(block.to_bits()+12));
    assert_ne!(invoke,0,"NSArray predicate has no invoke function");
    let invoke=GuestFunction::from_addr_with_thumb_bit(invoke);
    let stop:MutPtr<u8>=env.mem.alloc_and_write(0u8);
    let count:NSUInteger=msg![env;this count];
    let mut result=NSNotFound as NSUInteger;
    for step in 0..count {
        let index=if options & 2 != 0 {count-1-step}else{step};
        let object:id=msg![env;this objectAtIndex:index];
        let matched:bool=invoke.call_from_host(env,(block.cast_const(),object,index,stop));
        if matched {result=index;break;}
        if env.mem.read(stop)!=0 {break;}
    }
    env.mem.free(stop.cast());
    result
}

- (NSUInteger)indexOfObject:(id)object {''')
