"""Register Foundation maps using the existing zeroing-weak runtime."""


def apply(root, replace_once):
    replace_once(root / 'src/frameworks/foundation.rs', 'pub mod ns_hash_table;',
                 'pub mod ns_hash_table;\npub mod ns_map_table;')
    replace_once(root / 'src/frameworks/foundation.rs', '        ns_hash_table::CLASSES,',
                 '        ns_hash_table::CLASSES,\n        ns_map_table::CLASSES,')
    replace_once(root / 'src/frameworks/foundation.rs', '        ns_file_manager::FUNCTIONS,',
                 '        ns_file_manager::FUNCTIONS,\n        ns_map_table::FUNCTIONS,')
    # NSCache retains keys; unlike NSDictionary it does not require NSCopying.
    cache = root / 'src/frameworks/foundation/ns_file_handle.rs'
    replace_once(cache, '''    let dict: id = msg_class![env; NSMutableDictionary new];
    let empty_name''', '''    let dict: id = msg_class![env; NSMapTable new];
    let empty_name''')
    replace_once(cache, '''    let existing: id = msg![env; dict objectForKey:key];
    if existing != nil {''', '''    let existing = super::ns_map_table::stored_key(env, dict, key);
    let key = if existing == nil { key } else { existing };
    if existing != nil {''')
    replace_once(cache, '''    if dict == nil || key == nil { return; }
    {
        let h = env.objc.borrow_mut::<NSCacheHostObject>(this);''',
                 '''    if dict == nil || key == nil { return; }
    let key = super::ns_map_table::stored_key(env, dict, key);
    if key == nil { return; }
    {
        let h = env.objc.borrow_mut::<NSCacheHostObject>(this);''')
    replace_once(root / 'src/objc.rs', 'mod weak;', 'pub(crate) mod weak;')
    replace_once(root / 'src/frameworks/foundation/ns_enumerator.rs',
                 '@implementation NSEnumerator: NSObject', '''@implementation NSEnumerator: NSObject
- (id)allObjects {
    let mut remaining = Vec::new();
    loop {
        let object: id = msg![env; this nextObject];
        if object == nil { break; }
        crate::objc::retain(env, object);
        remaining.push(object);
    }
    let array = super::ns_array::from_vec(env, remaining);
    crate::objc::autorelease(env, array)
}''')
