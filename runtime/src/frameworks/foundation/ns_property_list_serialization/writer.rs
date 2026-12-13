/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
use super::*;
use std::collections::HashSet;

// The legacy serializer substitutes descriptions for unknown classes. A
// public plist write must instead reject invalid keys, values, and cycles.
fn checked(env: &mut Environment, obj: id, path: &mut HashSet<id>) -> Option<Value> {
    if obj == nil || path.len() >= 128 || !path.insert(obj) {
        return None;
    }
    let class: Class = msg![env;obj class];
    let dict = env.objc.get_known_class("NSDictionary", &mut env.mem);
    let array = env.objc.get_known_class("NSArray", &mut env.mem);
    let string = env.objc.get_known_class("NSString", &mut env.mem);
    let value = if env.objc.class_is_subclass_of(class, dict) {
        let keys: id = msg![env;obj allKeys];
        let count: NSUInteger = msg![env;keys count];
        let mut result = plist::Dictionary::new();
        for i in 0..count {
            let key: id = msg![env;keys objectAtIndex:i];
            let valid: bool = msg![env;key isKindOfClass:string];
            if !valid {
                return None;
            }
            let item: id = msg![env;obj objectForKey:key];
            let key = ns_string::to_rust_string(env, key).into_owned();
            result.insert(key, checked(env, item, path)?);
        }
        Value::Dictionary(result)
    } else if env.objc.class_is_subclass_of(class, array) {
        let count: NSUInteger = msg![env;obj count];
        let mut items = Vec::new();
        for i in 0..count {
            let item: id = msg![env;obj objectAtIndex:i];
            items.push(checked(env, item, path)?);
        }
        Value::Array(items)
    } else if env.objc.class_is_subclass_of(class, string) {
        Value::String(ns_string::to_rust_string(env, obj).into_owned())
    } else {
        let valid = ["NSData", "NSDate", "NSNumber"].iter().any(|name| {
            let base = env.objc.get_known_class(name, &mut env.mem);
            env.objc.class_is_subclass_of(class, base)
        });
        if !valid {
            return None;
        }
        serialize_plist(env, obj)
    };
    path.remove(&obj);
    Some(value)
}

pub(super) fn encode(
    env: &mut Environment,
    plist: id,
    format: NSPropertyListFormat,
) -> Option<Vec<u8>> {
    let root = checked(env, plist, &mut HashSet::new())?;
    let mut buffer = Vec::new();
    match format {
        NSPropertyListBinaryFormat_v1_0 => root.to_writer_binary(&mut buffer).ok()?,
        NSPropertyListXMLFormat_v1_0 => root.to_writer_xml(&mut buffer).ok()?,
        _ => return None,
    }
    Some(buffer)
}

pub(super) fn write(
    env: &mut Environment,
    plist: id,
    format: NSPropertyListFormat,
    error: MutPtr<id>,
) -> id {
    if let Some(data) = encode(env, plist, format) {
        if let Ok(len) = u32::try_from(data.len()) {
            let ptr = env.mem.alloc(len);
            env.mem.bytes_at_mut(ptr.cast(), len).copy_from_slice(&data);
            return msg_class![env;NSData dataWithBytesNoCopy:ptr length:len];
        }
    }
    if !error.is_null() {
        let domain = ns_string::get_static_str(env, "NSCocoaErrorDomain");
        let failure: id = msg_class![env;NSError errorWithDomain:domain code:3851i32 userInfo:nil];
        env.mem.write(error, failure);
    }
    nil
}
