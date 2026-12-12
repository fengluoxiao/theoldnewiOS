//! Native libxml parser plus directly dereferenced Darwin ARM32 tree layouts.
use crate::{
    abi::{CallFromHost, GuestFunction},
    mem::{ConstPtr, MutPtr},
    Environment,
};
use std::sync::atomic::{AtomicU32, Ordering};
static FREED: AtomicU32 = AtomicU32::new(0);
fn proc(env: &mut Environment, name: &str) -> GuestFunction {
    env.dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, name)
        .unwrap()
}
fn word(env: &Environment, p: u32, offset: u32) -> u32 {
    env.mem.read(ConstPtr::<u32>::from_bits(p + offset))
}
fn text(env: &Environment, p: u32) -> String {
    env.mem
        .cstr_at_utf8(ConstPtr::from_bits(p))
        .unwrap()
        .to_owned()
}
fn cstr(env: &mut Environment, s: &str) -> u32 {
    env.mem.alloc_and_write_cstr(s.as_bytes()).to_bits()
}
fn deregister(env: &mut Environment, node: u32) {
    assert_ne!(word(env, node, 4), 0);
    FREED.fetch_add(1, Ordering::SeqCst);
}
pub(crate) fn run(env: &mut Environment) {
    FREED.store(0, Ordering::SeqCst);
    let callback = env.dyld.create_guest_function(
        &mut env.mem,
        "ci_xml_deregister",
        &(deregister as fn(&mut Environment, _) -> _),
    );
    let callback = callback.to_ptr().to_bits();
    let old: u32 = proc(env, "_xmlDeregisterNodeDefault").call_from_host(env, (callback,));
    let input=cstr(env,"<?xml version='1.0'?><page xmlns:x='urn:bridge' title='before'><x:item>中文</x:item><!--ok--><next/></page>");
    let size = env
        .mem
        .cstr_at_utf8(ConstPtr::from_bits(input))
        .unwrap()
        .len() as u32;
    let doc: u32 = proc(env, "_xmlReadMemory").call_from_host(env, (input, size, 0u32, 0u32, 0i32));
    assert_ne!(doc, 0);
    assert_eq!(word(env, doc, 4), 9);
    let root: u32 = proc(env, "_xmlDocGetRootElement").call_from_host(env, (doc,));
    assert_ne!(root, 0);
    assert_eq!(word(env, doc, 12), root);
    assert_eq!(word(env, root, 4), 1);
    assert_eq!(word(env, root, 20), doc);
    assert_eq!(word(env, root, 32), doc);
    assert_eq!(text(env, word(env, root, 8)), "page");
    env.mem.write(MutPtr::<u32>::from_bits(root), 0x12345678u32);
    let item = word(env, root, 12);
    let ns = word(env, item, 36);
    assert_ne!(ns, 0);
    assert_eq!(word(env, ns, 4), 18);
    assert_eq!(text(env, word(env, ns, 8)), "urn:bridge");
    let content = word(env, item, 12);
    assert_eq!(word(env, content, 4), 3);
    assert_eq!(text(env, word(env, content, 40)), "中文");
    let comment = word(env, item, 24);
    assert_eq!(word(env, comment, 28), item);
    assert_eq!(word(env, comment, 4), 8);
    let key = cstr(env, "title");
    let value = cstr(env, "after");
    let attr: u32 = proc(env, "_xmlSetProp").call_from_host(env, (root, key, value));
    assert_eq!(word(env, root, 44), attr);
    assert_eq!(word(env, attr, 4), 2);
    let attr_text = word(env, attr, 12);
    assert_eq!(text(env, word(env, attr_text, 40)), "after");
    assert_eq!(word(env, root, 0), 0x12345678);
    let name = cstr(env, "created");
    let child: u32 = proc(env, "_xmlNewNode").call_from_host(env, (0u32, name));
    assert_ne!(child, 0);
    let returned: u32 = proc(env, "_xmlAddChild").call_from_host(env, (root, child));
    assert_eq!(returned, child);
    assert_eq!(word(env, child, 20), root);
    assert_eq!(word(env, root, 16), child);
    let _: () = proc(env, "_xmlUnlinkNode").call_from_host(env, (child,));
    assert_eq!(word(env, child, 20), 0);
    assert_ne!(word(env, root, 16), child);
    let _: u32 = proc(env, "_xmlAddChild").call_from_host(env, (root, child));
    let again: u32 = proc(env, "_xmlDocGetRootElement").call_from_host(env, (doc,));
    assert_eq!(again, root);
    assert_eq!(word(env, root, 0), 0x12345678);
    let copy: u32 = proc(env, "_xmlCopyNode").call_from_host(env, (root, 1i32));
    assert_ne!(copy, root);
    assert_eq!(word(env, copy, 0), 0);
    assert_eq!(word(env, copy, 4), 1);
    let _: () = proc(env, "_xmlFreeNode").call_from_host(env, (copy,));
    let _: () = proc(env, "_xmlFreeDoc").call_from_host(env, (doc,));
    assert!(FREED.load(Ordering::SeqCst) >= 8);
    let _: u32 = proc(env, "_xmlDeregisterNodeDefault").call_from_host(env, (old,));
    for p in [input, key, value, name] {
        env.mem.free(crate::mem::MutVoidPtr::from_bits(p));
    }
    eprintln!("[CI-XML-TREE-ABI-TEST] native iOS27 parser, ARM32 document/node/attribute/namespace layouts, Unicode content, identity, private data, mutation, unlink/relink, copies and destruction callbacks passed");
}
