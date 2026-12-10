"""Decode keyed archives as identity-preserving graphs, including nil and cycles."""


def apply(root, replace_once):
    path = root / 'src/frameworks/foundation/ns_keyed_unarchiver.rs'
    replace_once(path, '''    let key_idx = key.get() as usize;
    if key_idx >= host_obj.already_unarchived.len() {''', '''    let key_idx = key.get() as usize;
    // UID zero is the archive's nil sentinel, not the literal "$null" string.
    if key_idx == 0 { return nil; }
    if key_idx >= host_obj.already_unarchived.len() {''')
    replace_once(path, '''            let new_object: id = msg![env; class alloc];
            let new_object: id = msg![env; new_object initWithCoder:unarchiver];''', '''            let new_object: id = msg![env; class alloc];
            // NSCoding graphs can refer back to an object while its initializer
            // is still decoding children. Publish the allocation before that
            // reentry; the final result below handles class-cluster replacement.
            borrow_host_obj(env, unarchiver).already_unarchived[key_idx] = Some(new_object);
            let new_object: id = msg![env; new_object initWithCoder:unarchiver];''')
    replace_once(path, '''    let bytes = get_value_to_decode_for_key(env, unarchiver, key)
        .unwrap()
        .as_data()
        .unwrap()
        .to_vec();''', '''    // A missing keyed byte field decodes to zero bytes. Do not unwind the
    // native host when reading an empty/older NSCoding record.
    let bytes = get_value_to_decode_for_key(env, unarchiver, key)
        .and_then(Value::as_data)
        .map_or_else(Vec::new, |bytes| bytes.to_vec());''')
    replace_once(path, '''    assert!(is_mutable); // TODO
    let data: id = msg_class![env; NSMutableData alloc];''', '''    let data: id = if is_mutable {
        msg_class![env; NSMutableData alloc]
    } else {
        msg_class![env; NSData alloc]
    };''')
