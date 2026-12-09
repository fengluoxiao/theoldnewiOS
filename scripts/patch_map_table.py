"""Register Foundation maps using the existing zeroing-weak runtime."""


def apply(root, replace_once):
    replace_once(root / 'src/frameworks/foundation.rs', 'pub mod ns_hash_table;',
                 'pub mod ns_hash_table;\npub mod ns_map_table;')
    replace_once(root / 'src/frameworks/foundation.rs', '        ns_hash_table::CLASSES,',
                 '        ns_hash_table::CLASSES,\n        ns_map_table::CLASSES,')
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
