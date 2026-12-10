/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! MediaServices weak NSString lookup in the guest framework namespace.
//! ARMv7 reference: symbol C string first, framework NSString second; load the
//! named framework, dlsym, dereference its object slot, retain/autorelease.
mod dependencies;
use crate::dyld::{Dyld, FunctionExports, HostConstant, HostDylib, DYLIB_LIST};
use crate::export_c_func;
use crate::frameworks::foundation::ns_string;
use crate::{
    mem::ConstPtr,
    objc::{autorelease, id, nil, retain},
    Environment,
};
use std::collections::{HashSet, VecDeque};

fn MSVWeakLinkStringConstant(env: &mut Environment, name: ConstPtr<u8>, framework: id) -> id {
    if name.is_null() || framework == nil {
        return nil;
    }
    let Ok(name) = env.mem.cstr_at_utf8(name) else {
        return nil;
    };
    let symbol = format!("_{name}");
    let framework = ns_string::to_rust_string(env, framework).into_owned();
    let Some(library) = DYLIB_LIST.iter().find(|library| {
        library.path == framework
            || library.path.rsplit('/').next() == Some(framework.as_str())
            || library.aliases.iter().any(|alias| *alias == framework)
    }) else {
        return nil;
    };
    // dlsym(handle, name) also searches that image's dependencies. Do not
    // advertise an absent root framework or search unrelated namespaces.
    let mut pending = VecDeque::from([library.path]);
    let mut visited = HashSet::new();
    while let Some(path) = pending.pop_front() {
        if !visited.insert(path) {
            continue;
        }
        if let Some(provider) = DYLIB_LIST
            .iter()
            .find(|item| item.path == path || item.aliases.contains(&path))
        {
            if let Some((_, template)) = provider
                .constant_exports
                .iter()
                .flat_map(|list| list.iter())
                .find(|(name, _)| *name == symbol)
            {
                return match template {
                    HostConstant::NSString(_) => {
                        let address = Dyld::resolve_host_data(env, &symbol).unwrap();
                        let object: id = env.mem.read(address.cast());
                        let object = retain(env, object);
                        autorelease(env, object)
                    }
                    HostConstant::NullPtr | HostConstant::Custom(_) => nil,
                };
            }
        }
        if let Ok(index) = dependencies::LIST.binary_search_by_key(&path, |(name, _)| *name) {
            pending.extend(dependencies::LIST[index].1.iter().copied());
        }
    }
    nil
}
pub const FUNCTIONS: FunctionExports = &[export_c_func!(MSVWeakLinkStringConstant(_, _))];
pub const DYLIB: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/MediaServices.framework/MediaServices",
    aliases: &[],
    class_exports: &[],
    constant_exports: &[],
    function_exports: &[FUNCTIONS],
};
