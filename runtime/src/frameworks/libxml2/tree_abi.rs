/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Stable ARM32 views of libxml2's public tree structures. Native pointers
//! remain private; the actual native parser and tree operations remain in use.
use super::*;
use std::collections::HashSet;

#[derive(Default)]
pub(super) struct State {
    objects: HashMap<usize, Object>,
    roots: HashSet<usize>,
    owned_docs: HashSet<usize>,
    namespace_roots: HashSet<usize>,
    register: HashMap<usize, u32>,
    deregister: HashMap<usize, u32>,
    default_register: u32,
    default_deregister: u32,
}
struct Object {
    guest: u32,
    namespace: bool,
    strings: HashMap<u32, (Vec<u8>, u32)>,
    notified: bool,
}
impl Drop for State {
    fn drop(&mut self) {
        // Detached nodes belong to their creating environment as well.
        for &node in &self.roots {
            if !self.owned_docs.contains(&node)
                && self.objects.get(&node).is_some_and(|o| !o.namespace)
            {
                unsafe {
                    xml::xmlFreeNode(node as *mut xml::xmlNode);
                }
            }
        }
        for &doc in &self.owned_docs {
            unsafe {
                xml::xmlFreeDoc(doc as *mut xml::xmlDoc);
            }
        }
    }
}
fn state(env: &mut Environment) -> &mut State {
    &mut env.framework_state.libxml2.tree
}
fn write(env: &mut Environment, address: u32, offset: u32, value: u32) {
    env.mem
        .write(MutPtr::<u32>::from_bits(address + offset), value);
}
fn read(env: &Environment, address: u32, offset: u32) -> u32 {
    env.mem.read(Ptr::<u32, false>::from_bits(address + offset))
}
fn reserve(env: &mut Environment, pointer: usize, namespace: bool) -> u32 {
    if pointer == 0 {
        return 0;
    }
    if let Some(value) = state(env).objects.get(&pointer) {
        return value.guest;
    }
    let guest = env.mem.calloc(128).to_bits();
    let table = &mut env.framework_state.libxml2;
    if let Some(old) = table.by_ptr.insert(pointer, guest) {
        table.by_id.remove(&old);
    }
    table.by_id.insert(guest, pointer as *mut c_void);
    table.tree.objects.insert(
        pointer,
        Object {
            guest,
            namespace,
            strings: HashMap::new(),
            notified: false,
        },
    );
    guest
}
fn string_field(
    env: &mut Environment,
    pointer: usize,
    offset: u32,
    text: *const xml::xmlChar,
) -> u32 {
    if text.is_null() {
        return 0;
    }
    let bytes = unsafe { xml::read_xml_str(text) };
    if let Some((old, guest)) = state(env).objects[&pointer].strings.get(&offset) {
        if old == &bytes {
            return *guest;
        }
    }
    let guest = write_to_guest(env, &bytes);
    let old = state(env)
        .objects
        .get_mut(&pointer)
        .unwrap()
        .strings
        .insert(offset, (bytes, guest));
    if let Some((_, old)) = old {
        env.mem.free(MutVoidPtr::from_bits(old));
    }
    guest
}
fn snapshot(env: &mut Environment, roots: Vec<(usize, bool)>) -> HashSet<usize> {
    let mut seen = HashSet::new();
    let mut pending = roots;
    while let Some((pointer, namespace)) = pending.pop() {
        if pointer == 0 || !seen.insert(pointer) {
            continue;
        }
        let guest = reserve(env, pointer, namespace);
        if namespace {
            let ns = pointer as *const xml::xmlNs;
            let next = unsafe { xml::hxml_ns_next(ns) } as usize;
            let next_guest = reserve(env, next, true);
            write(env, guest, 0, next_guest);
            write(env, guest, 4, 18);
            for (offset, text) in [
                (8, unsafe { xml::hxml_ns_href(ns) }),
                (12, unsafe { xml::hxml_ns_prefix(ns) }),
            ] {
                let value = string_field(env, pointer, offset, text);
                write(env, guest, offset, value);
            }
            pending.push((next, true));
            continue;
        }
        let node = pointer as *const xml::xmlNode;
        let kind = unsafe { xml::hxml_node_type(node) };
        write(env, guest, 4, kind as u32);
        let name = string_field(env, pointer, 8, unsafe { xml::hxml_node_name(node) });
        write(env, guest, 8, name);
        // _private at offset zero belongs to guest clients. Never overwrite it
        // during a refresh or store guest Objective-C addresses in native data.
        let links = [
            (12, unsafe { xml::hxml_node_children(node) } as usize),
            (16, unsafe { xml::hxml_node_last(node) } as usize),
            (20, unsafe { xml::hxml_node_parent(node) } as usize),
            (24, unsafe { xml::hxml_node_next(node) } as usize),
            (28, unsafe { xml::hxml_node_prev(node) } as usize),
            (32, unsafe { xml::hxml_node_doc(node) } as usize),
        ];
        for (offset, target) in links {
            let value = reserve(env, target, false);
            write(env, guest, offset, value);
            pending.push((target, false));
        }
        if kind == 9 || kind == 13 {
            let doc = pointer as *const xml::xmlDoc;
            for (offset, text) in [
                (56, unsafe { xml::hxml_doc_version(doc) }),
                (60, unsafe { xml::hxml_doc_encoding(doc) }),
                (72, unsafe { xml::hxml_doc_url(doc) }),
            ] {
                let value = string_field(env, pointer, offset, text);
                write(env, guest, offset, value);
            }
            write(env, guest, 40, unsafe { xml::hxml_doc_standalone(doc) }
                as u32);
        } else {
            let ns = unsafe { xml::hxml_node_ns(node) } as usize;
            let value = reserve(env, ns, true);
            write(env, guest, 36, value);
            pending.push((ns, true));
            if kind == 1 {
                let properties = unsafe { xml::hxml_node_properties(node) } as usize;
                let value = reserve(env, properties, false);
                write(env, guest, 44, value);
                pending.push((properties, false));
                let ns = unsafe { xml::hxml_node_ns_def(node) } as usize;
                let value = reserve(env, ns, true);
                write(env, guest, 48, value);
                pending.push((ns, true));
            } else if matches!(kind, 3 | 4 | 5 | 7 | 8) {
                let value = string_field(env, pointer, 40, unsafe {
                    xml::hxml_node_raw_content(node)
                });
                write(env, guest, 40, value);
            }
            if kind != 2 {
                write(env, guest, 56, unsafe { xml::hxml_node_line(node) } as u32);
            }
        }
    }
    notify_new(env);
    seen
}
pub(super) fn expose(env: &mut Environment, handle: u32, kind: &str) -> u32 {
    let pointer = ptr_for(handle, env) as usize;
    if pointer == 0 {
        return 0;
    }
    if let Some(object) = state(env).objects.get(&pointer) {
        return object.guest;
    }
    let namespace = kind == "ns";
    let guest = reserve(env, pointer, namespace);
    if namespace {
        state(env).namespace_roots.insert(pointer);
        let next = unsafe { xml::hxml_ns_next(pointer as *const xml::xmlNs) } as usize;
        let next_guest = reserve(env, next, true);
        write(env, guest, 0, next_guest);
        write(env, guest, 4, 18);
        for (offset, text) in [
            (8, unsafe {
                xml::hxml_ns_href(pointer as *const xml::xmlNs)
            }),
            (12, unsafe {
                xml::hxml_ns_prefix(pointer as *const xml::xmlNs)
            }),
        ] {
            let value = string_field(env, pointer, offset, text);
            write(env, guest, offset, value);
        }
        return guest;
    }
    let node = pointer as *const xml::xmlNode;
    let ty = unsafe { xml::hxml_node_type(node) };
    if ty == 9 || ty == 13 {
        state(env).owned_docs.insert(pointer);
        state(env).roots.insert(pointer);
    } else if unsafe { xml::hxml_node_parent(node) }.is_null() {
        state(env).roots.insert(pointer);
    }
    snapshot(env, vec![(pointer, false)]);
    guest
}
pub(super) fn refresh(env: &mut Environment) {
    // A formerly detached node may now belong to a document or sibling tree.
    // Keep only actual roots so teardown never frees it twice.
    state(env).roots.retain(|&pointer| unsafe {
        let node = pointer as *const xml::xmlNode;
        matches!(xml::hxml_node_type(node), 9 | 13) || xml::hxml_node_parent(node).is_null()
    });
    let current = state(env);
    let roots: Vec<_> = current
        .roots
        .iter()
        .map(|&p| (p, false))
        .chain(current.namespace_roots.iter().map(|&p| (p, true)))
        .collect();
    let live = snapshot(env, roots);
    let removed: Vec<_> = state(env)
        .objects
        .keys()
        .filter(|p| !live.contains(p))
        .copied()
        .collect();
    notify_removed(env, &removed);
    finish_free(env, removed);
}
pub(super) fn detach_root(env: &mut Environment, handle: u32) {
    let pointer = ptr_for(handle, env) as usize;
    if pointer != 0 {
        state(env).roots.insert(pointer);
    }
}
pub(super) fn forget_root(env: &mut Environment, handle: u32) {
    let pointer = ptr_for(handle, env) as usize;
    state(env).roots.remove(&pointer);
}
pub(super) fn prepare_free(env: &mut Environment, handle: u32, name: &str) -> Vec<usize> {
    let pointer = ptr_for(handle, env) as usize;
    if pointer == 0 {
        return Vec::new();
    }
    let Some(object) = state(env).objects.get(&pointer) else {
        return Vec::new();
    };
    let mut pending = vec![object.guest];
    let mut seen = HashSet::new();
    let mut result = Vec::new();
    while let Some(guest) = pending.pop() {
        if guest == 0 || !seen.insert(guest) {
            continue;
        }
        let native = ptr_for(guest, env) as usize;
        let Some(object) = state(env).objects.get(&native) else {
            continue;
        };
        let namespace = object.namespace;
        result.push(native);
        if namespace {
            if guest != handle || name.ends_with("List") {
                pending.push(read(env, guest, 0));
            }
            continue;
        }
        pending.push(read(env, guest, 12));
        if guest != handle || name.ends_with("List") {
            pending.push(read(env, guest, 24));
        }
        if read(env, guest, 4) == 1 {
            pending.push(read(env, guest, 44));
            pending.push(read(env, guest, 48));
        }
    }
    notify_removed(env, &result);
    result
}
pub(super) fn finish_free(env: &mut Environment, objects: Vec<usize>) {
    for native in objects {
        let table = &mut env.framework_state.libxml2;
        table.tree.roots.remove(&native);
        table.tree.owned_docs.remove(&native);
        table.tree.namespace_roots.remove(&native);
        table.by_ptr.remove(&native);
        if let Some(object) = table.tree.objects.remove(&native) {
            table.by_id.remove(&object.guest);
            env.mem.free(MutVoidPtr::from_bits(object.guest));
            for (_, (_, pointer)) in object.strings {
                env.mem.free(MutVoidPtr::from_bits(pointer));
            }
        }
    }
}

fn callback(env: &mut Environment, register: bool) -> u32 {
    let thread = env.current_thread;
    let state = state(env);
    if register {
        state
            .register
            .get(&thread)
            .copied()
            .unwrap_or(state.default_register)
    } else {
        state
            .deregister
            .get(&thread)
            .copied()
            .unwrap_or(state.default_deregister)
    }
}
fn invoke_callback(env: &mut Environment, function: u32, guest: u32) {
    if function != 0 {
        use crate::abi::{CallFromHost, GuestFunction};
        let _: () = GuestFunction::from_addr_with_thumb_bit(function).call_from_host(env, (guest,));
    }
}
fn notify_new(env: &mut Environment) {
    let function = callback(env, true);
    let new: Vec<_> = state(env)
        .objects
        .values_mut()
        .filter_map(|o| {
            if o.notified || o.namespace {
                None
            } else {
                o.notified = true;
                Some(o.guest)
            }
        })
        .collect();
    for guest in new {
        invoke_callback(env, function, guest);
    }
}
fn notify_removed(env: &mut Environment, objects: &[usize]) {
    let function = callback(env, false);
    let guests: Vec<_> = objects
        .iter()
        .filter_map(|p| {
            state(env)
                .objects
                .get(p)
                .filter(|o| !o.namespace)
                .map(|o| o.guest)
        })
        .collect();
    for guest in guests {
        invoke_callback(env, function, guest);
    }
}
#[allow(non_snake_case)]
fn xmlInitParser(_env: &mut Environment) {
    xml::init_once();
}
#[allow(non_snake_case)]
fn xmlRegisterNodeDefault(env: &mut Environment, value: u32) -> u32 {
    let old = callback(env, true);
    let thread = env.current_thread;
    state(env).register.insert(thread, value);
    old
}
#[allow(non_snake_case)]
fn xmlDeregisterNodeDefault(env: &mut Environment, value: u32) -> u32 {
    let old = callback(env, false);
    let thread = env.current_thread;
    state(env).deregister.insert(thread, value);
    old
}
#[allow(non_snake_case)]
fn xmlThrDefRegisterNodeDefault(env: &mut Environment, value: u32) -> u32 {
    std::mem::replace(&mut state(env).default_register, value)
}
#[allow(non_snake_case)]
fn xmlThrDefDeregisterNodeDefault(env: &mut Environment, value: u32) -> u32 {
    std::mem::replace(&mut state(env).default_deregister, value)
}
pub(super) const FUNCTIONS: FunctionExports = &[
    export_c_func!(xmlInitParser()),
    export_c_func!(xmlRegisterNodeDefault(_)),
    export_c_func!(xmlDeregisterNodeDefault(_)),
    export_c_func!(xmlThrDefRegisterNodeDefault(_)),
    export_c_func!(xmlThrDefDeregisterNodeDefault(_)),
];
