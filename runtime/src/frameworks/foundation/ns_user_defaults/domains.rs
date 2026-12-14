//! Persistent domains are shared within an Environment, never with the host.
use super::*;
use crate::objc::retain;
use std::collections::{HashMap, HashSet};

#[derive(Default)]
pub(super) struct Store {
    // The store owns the dictionaries. Each defaults instance retains its own.
    dictionaries: HashMap<String, id>,
    dirty: HashSet<String>,
}

fn name(env: &mut Environment, domain: id) -> Option<String> {
    let name = if domain == nil {
        env.bundle.bundle_identifier().to_owned()
    } else {
        to_rust_string(env, domain).into_owned()
    };
    // Each identifier must fit in one guest path component, including ".plist".
    if name.is_empty()
        || name.len() > 249
        || matches!(name.as_str(), "." | "..")
        || name.contains(['/', '\\', '\0', ':'])
    {
        return None;
    }
    Some(name)
}

fn path(env: &mut Environment, domain: &str) -> id {
    let file = env
        .fs
        .home_directory()
        .join("Library/Preferences")
        .join(format!("{domain}.plist"));
    ns_string::from_rust_string(env, file.as_str().to_owned())
}

fn get(env: &mut Environment, domain: String) -> id {
    if let Some(&dict) = State::get(env).domains.dictionaries.get(&domain) {
        return dict;
    }
    let file = path(env, &domain);
    let saved: id = msg_class![env; NSDictionary dictionaryWithContentsOfFile:file];
    release(env, file);
    let dict: id = if saved == nil {
        msg_class![env; NSMutableDictionary new]
    } else {
        msg![env; saved mutableCopy]
    };
    State::get(env).domains.dictionaries.insert(domain, dict);
    dict
}

pub(crate) fn dictionary(env: &mut Environment, domain: id) -> id {
    let Some(name) = name(env, domain) else {
        return nil;
    };
    get(env, name)
}

pub(super) fn initialize(env: &mut Environment, this: id, suite: id) -> id {
    let dict = dictionary(env, suite);
    if dict == nil {
        release(env, this);
        return nil;
    }
    retain(env, dict);
    let languages: id = msg_class![env; NSLocale preferredLanguages];
    let key = ns_string::get_static_str(env, "AppleLanguages");
    let global: id = msg_class![env; NSMutableDictionary new];
    () = msg![env; global setObject:languages forKey:key];
    let h = env.objc.borrow_mut::<NSUserDefaultsHostObject>(this);
    let old = std::mem::replace(&mut h.app_domain_dict, dict);
    let old_global = std::mem::replace(&mut h.global_domain_dict, global);
    release(env, old);
    release(env, old_global);
    this
}

pub(super) fn search_suite(env: &mut Environment, this: id, domain: id, add: bool) {
    let Some(name) = name(env, domain) else {
        return;
    };
    let h = env.objc.borrow_mut::<NSUserDefaultsHostObject>(this);
    h.suites.retain(|s| s != &name);
    if add {
        h.suites.push(name);
    }
}

pub(super) fn search_list(env: &mut Environment, this: id) -> Vec<id> {
    let suites = env
        .objc
        .borrow::<NSUserDefaultsHostObject>(this)
        .suites
        .clone();
    suites.into_iter().map(|s| get(env, s)).collect()
}

fn mark(env: &mut Environment, dict: id) {
    let store = &mut State::get(env).domains;
    if let Some((key, _)) = store.dictionaries.iter().find(|(_, value)| **value == dict) {
        store.dirty.insert(key.clone());
    }
}

pub(crate) fn set(env: &mut Environment, dict: id, key: id, value: id) {
    if dict == nil || key == nil {
        return;
    }
    if value == nil {
        () = msg![env; dict removeObjectForKey:key];
    } else {
        () = msg![env; dict setObject:value forKey:key];
    }
    mark(env, dict);
}

pub(super) fn replace(env: &mut Environment, domain: id, value: id) {
    let dict = dictionary(env, domain);
    if dict == nil || dict == value {
        return;
    }
    () = msg![env; dict removeAllObjects];
    if value != nil {
        () = msg![env; dict addEntriesFromDictionary:value];
    }
    mark(env, dict);
}

pub(super) fn snapshot(env: &mut Environment, domain: id) -> id {
    let dict = dictionary(env, domain);
    let count: u32 = msg![env; dict count];
    if count == 0 {
        return nil;
    }
    let copy: id = msg![env; dict copy];
    autorelease(env, copy)
}

fn flush(env: &mut Environment, domain: String) -> bool {
    let store = &mut State::get(env).domains;
    if !store.dirty.remove(&domain) {
        return true;
    }
    let dict = store.dictionaries[&domain];
    let dir = env.fs.home_directory().join("Library/Preferences");
    let _ = env.fs.create_dir_all(dir);
    let file = path(env, &domain);
    let ok: bool = msg![env; dict writeToFile:file atomically:true];
    release(env, file);
    if !ok {
        State::get(env).domains.dirty.insert(domain);
    }
    ok
}

pub(crate) fn synchronize_domain(env: &mut Environment, domain: id) -> bool {
    let Some(name) = name(env, domain) else {
        return false;
    };
    flush(env, name)
}

pub(super) fn synchronize(env: &mut Environment) -> bool {
    // UIApplication synchronizes the standard instance at termination. Flush
    // named suites too, without overwriting files we only opened for reading.
    let dirty = State::get(env).domains.dirty.clone();
    let mut ok = true;
    for domain in dirty {
        ok &= flush(env, domain);
    }
    ok
}
