/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Read JSExport declarations from ordinary Objective-C protocol metadata.
use super::{id, nil, ClassHostObject, ObjC};
use crate::{
    mem::{ConstPtr, ConstVoidPtr},
    Environment,
};
use std::collections::{BTreeMap, HashSet};

#[derive(Clone, Debug)]
pub(crate) struct Method {
    pub selector: String,
    pub types: String,
}
#[derive(Clone, Default, Debug)]
pub(crate) struct Property {
    pub get: String,
    pub set: Option<String>,
    pub value_type: Option<String>,
}
#[derive(Clone, Default, Debug)]
pub(crate) struct Exports {
    pub name: String,
    pub ancestry: Vec<String>,
    pub class: bool,
    pub block: Option<String>,
    pub methods: BTreeMap<String, Method>,
    pub properties: BTreeMap<String, Property>,
    pub constructors: Vec<Method>,
}
fn word(env: &Environment, address: u32) -> u32 {
    env.mem.read(ConstPtr::<u32>::from_bits(address))
}
fn string(env: &Environment, address: u32) -> String {
    if address == 0 {
        return String::new();
    }
    env.mem
        .cstr_at_utf8(ConstPtr::from_bits(address))
        .unwrap_or("")
        .to_owned()
}
fn protocols(env: &Environment, list: u32) -> Vec<u32> {
    if list == 0 {
        return Vec::new();
    }
    let count = word(env, list).min(4096);
    (0..count)
        .map(|i| word(env, list + 4 + i * 4))
        .filter(|&p| p != 0)
        .collect()
}
fn conforms(env: &Environment, protocol: u32, seen: &mut HashSet<u32>) -> bool {
    if !seen.insert(protocol) {
        return false;
    }
    string(env, word(env, protocol + 4)) == "JSExport"
        || protocols(env, word(env, protocol + 8))
            .iter()
            .any(|&parent| conforms(env, parent, seen))
}
fn js_name(selector: &str) -> String {
    let mut parts = selector.split(':');
    let mut name = parts.next().unwrap_or_default().to_owned();
    for part in parts.filter(|p| !p.is_empty()) {
        let mut chars = part.chars();
        if let Some(first) = chars.next() {
            name.extend(first.to_uppercase());
            name.extend(chars);
        }
    }
    name
}
fn visit(
    env: &Environment,
    protocol: u32,
    class: bool,
    out: &mut Exports,
    seen: &mut HashSet<u32>,
) {
    if !seen.insert(protocol) {
        return;
    }
    for parent in protocols(env, word(env, protocol + 8)) {
        visit(env, parent, class, out, seen);
    }
    let size = word(env, protocol + 32);
    let extended = if size >= 44 {
        word(env, protocol + 40)
    } else {
        0
    };
    let mut type_index = 0;
    let mut aliases = BTreeMap::new();
    let mut methods = Vec::new();
    for (field, is_class) in [(12, false), (16, true), (20, false), (24, true)] {
        let list = word(env, protocol + field);
        if list == 0 {
            continue;
        }
        let stride = word(env, list) & !3;
        let count = word(env, list + 4).min(16384);
        if stride < 12 || stride > 64 {
            continue;
        }
        for index in 0..count {
            let entry = list + 8 + stride * index;
            let selector = string(env, word(env, entry));
            let extended_type = if extended != 0 {
                word(env, extended + 4 * type_index)
            } else {
                0
            };
            type_index += 1;
            if is_class != class && !(class && selector.starts_with("init")) {
                continue;
            }
            let types = string(
                env,
                if extended_type != 0 {
                    extended_type
                } else {
                    word(env, entry + 4)
                },
            );
            if let Some((original, alias)) = selector.split_once("__JS_EXPORT_AS__") {
                aliases.insert(original.to_owned(), alias.trim_end_matches(':').to_owned());
            } else {
                methods.push(Method { selector, types });
            }
        }
    }
    for method in methods {
        if class && method.selector.starts_with("init") {
            out.constructors.push(method);
            continue;
        }
        let name = aliases
            .get(&method.selector)
            .cloned()
            .unwrap_or_else(|| js_name(&method.selector));
        out.methods.insert(name, method);
    }
    let list = if class {
        if size >= 52 {
            word(env, protocol + 48)
        } else {
            0
        }
    } else {
        word(env, protocol + 28)
    };
    if list != 0 {
        let stride = word(env, list) & !3;
        if (8..=64).contains(&stride) {
            for index in 0..word(env, list + 4).min(16384) {
                let entry = list + 8 + stride * index;
                let name = string(env, word(env, entry));
                let attributes = string(env, word(env, entry + 4));
                let mut chars = name.chars();
                let mut setter = "set".to_owned();
                if let Some(first) = chars.next() {
                    setter.extend(first.to_uppercase());
                    setter.extend(chars);
                }
                setter.push(':');
                let mut property = Property {
                    get: name.clone(),
                    set: Some(setter),
                    value_type: None,
                };
                for attribute in attributes.split(',') {
                    if attribute == "R" {
                        property.set = None;
                    } else if let Some(ty) = attribute.strip_prefix('T') {
                        property.value_type = Some(ty.to_owned());
                    } else if let Some(get) = attribute.strip_prefix('G') {
                        property.get = get.to_owned();
                    } else if let Some(set) = attribute.strip_prefix('S') {
                        property.set = Some(set.to_owned());
                    }
                }
                out.methods.retain(|_, m| {
                    m.selector != property.get && Some(&m.selector) != property.set.as_ref()
                });
                out.properties.insert(name, property);
            }
        }
    }
}
pub(crate) fn exports(env: &Environment, object: id) -> Exports {
    let is_class = env
        .objc
        .get_host_object(object)
        .is_some_and(|o| o.as_any().is::<ClassHostObject>());
    let mut class = if is_class {
        object
    } else {
        ObjC::read_isa(object, &env.mem)
    };
    let mut out = Exports {
        class: is_class,
        ..Default::default()
    };
    out.name = env
        .objc
        .try_get_class_name(class)
        .unwrap_or("NSObject")
        .to_owned();
    let mut chain = Vec::new();
    let mut visited = HashSet::new();
    while class != nil && visited.insert(class) {
        let Some(host) = env
            .objc
            .get_host_object(class)
            .and_then(|o| o.as_any().downcast_ref::<ClassHostObject>())
        else {
            break;
        };
        chain.push(host.binary_protocols);
        class = host.superclass;
        if class != nil {
            if let Some(name) = env.objc.try_get_class_name(class) {
                out.ancestry.push(name.to_owned());
            }
        }
    }
    let mut seen = HashSet::new();
    for list in chain.into_iter().rev() {
        for protocol in protocols(env, list.to_bits()) {
            if conforms(env, protocol, &mut HashSet::new()) {
                visit(env, protocol, is_class, &mut out, &mut seen);
            }
        }
    }
    out
}
