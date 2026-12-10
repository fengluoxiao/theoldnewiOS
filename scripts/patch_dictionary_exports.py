"""Implement dictionary C-array exports through public collection primitives."""


def apply(root, replace_once):
    path = root / 'src/frameworks/foundation/ns_dictionary.rs'
    before = '- (id)keyEnumerator {'
    methods = '''- (())getObjects:(MutPtr<id>)objects andKeys:(MutPtr<id>)keys {
    let count: NSUInteger = msg![env; this count];
    () = msg![env; this getObjects:objects andKeys:keys count:count];
}

- (())getObjects:(MutPtr<id>)objects andKeys:(MutPtr<id>)keys count:(NSUInteger)limit {
    let enumerator: id = msg![env; this keyEnumerator];
    for index in 0..limit {
        let key: id = msg![env; enumerator nextObject];
        if key == nil { break; }
        if !keys.is_null() { env.mem.write(keys + index, key); }
        if !objects.is_null() {
            let value: id = msg![env; this objectForKey:key];
            env.mem.write(objects + index, value);
        }
    }
}

'''
    replace_once(path, before, methods + before)
