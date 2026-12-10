"""Implement dictionary C-array exports through public collection primitives."""


def apply(root, replace_once):
    path = root / 'src/frameworks/foundation/ns_dictionary.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('fn init_with_dictionary_common(')
    end = source.index('\n/// Helper function so share', start)
    source = source[:start] + '''fn init_with_dictionary_common(env: &mut Environment, this: id, other: id) -> id {
    init_with_dictionary_copy_common(env, this, other, false)
}

fn init_with_dictionary_copy_common(env: &mut Environment, this: id, other: id, copy_items: bool) -> id {
    // Collection subclasses may implement their primitives in guest code.
    // Do not reinterpret the source's host object as our concrete HashMap.
    let mut destination = DictionaryHostObject::default();
    let enumerator: id = msg![env; other keyEnumerator];
    loop {
        let key: id = msg![env; enumerator nextObject];
        if key == nil { break; }
        let value: id = msg![env; other objectForKey:key];
        let stored: id = if copy_items { msg![env; value copy] } else { value };
        destination.insert(env, key, stored, true);
        if copy_items { release(env, stored); }
    }
    *env.objc.borrow_mut::<DictionaryHostObject>(this) = destination;
    this
}
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
    before = '- (id)keyEnumerator {'
    methods = '''- (id)initWithDictionary:(id)dictionary copyItems:(bool)copy_items {
    init_with_dictionary_copy_common(env, this, dictionary, copy_items)
}

- (())getObjects:(MutPtr<id>)objects andKeys:(MutPtr<id>)keys {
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
