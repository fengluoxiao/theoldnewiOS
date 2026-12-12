//! Native libxml parser plus directly dereferenced Darwin ARM32 tree layouts.
use crate::{
    abi::{CallFromHost, GuestFunction},
    mem::{ConstPtr, MutPtr},
    Environment,
};
use std::sync::atomic::{AtomicU32, Ordering};
static FREED: AtomicU32 = AtomicU32::new(0);
static ERRORS: AtomicU32 = AtomicU32::new(0);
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
fn parser_error(env: &mut Environment, context: u32, format: u32, message: u32) {
    assert_eq!(context, 0x1234);
    assert_eq!(text(env, format), "%s");
    assert!(!text(env, message).is_empty());
    ERRORS.fetch_add(1, Ordering::SeqCst);
}
pub(crate) fn run(env: &mut Environment) {
    check_memory_variables(env);
    ERRORS.store(0, Ordering::SeqCst);
    let handler = env
        .dyld
        .create_guest_function(
            &mut env.mem,
            "ci_xml_error",
            &(parser_error as fn(&mut Environment, _, _, _) -> _),
        )
        .to_ptr()
        .to_bits();
    let _: () = proc(env, "_xmlSetGenericErrorFunc").call_from_host(env, (0x1234u32, handler));
    let bad = cstr(env, "<broken>");
    let invalid: u32 =
        proc(env, "_xmlReadMemory").call_from_host(env, (bad, 8u32, 0u32, 0u32, 0i32));
    assert_eq!(invalid, 0);
    assert!(ERRORS.load(Ordering::SeqCst) > 0);
    let _: () = proc(env, "_xmlSetGenericErrorFunc").call_from_host(env, (0u32, 0u32));
    env.mem.free(crate::mem::MutVoidPtr::from_bits(bad));
    eprintln!("[CI-XML-ERROR-ABI-TEST] native iOS27 parse failure preserves null result and delivers the actual diagnostic through an ARM32 variadic callback passed");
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
    let content: u32 = proc(env, "_xmlNodeGetContent").call_from_host(env, (item,));
    assert_eq!(text(env, content), "中文");
    let _: () = memory_function(env, "_xmlFree").call_from_host(env, (content,));
    let value_copy: u32 = proc(env, "_xmlGetProp").call_from_host(env, (root, key));
    assert_eq!(text(env, value_copy), "after");
    let _: () = memory_function(env, "_xmlFree").call_from_host(env, (value_copy,));
    let out = env.mem.alloc_and_write(0u32);
    let length = env.mem.alloc_and_write(0i32);
    let _: () =
        proc(env, "_xmlDocDumpMemory").call_from_host(env, (doc, out.to_bits(), length.to_bits()));
    let buffer = env.mem.read(out);
    let count = env.mem.read(length);
    assert!(count > 0);
    let roundtrip: u32 =
        proc(env, "_xmlReadMemory").call_from_host(env, (buffer, count as u32, 0u32, 0u32, 0i32));
    assert_ne!(roundtrip, 0);
    let roundtrip_root: u32 = proc(env, "_xmlDocGetRootElement").call_from_host(env, (roundtrip,));
    let roundtrip_text: u32 =
        proc(env, "_xmlNodeGetContent").call_from_host(env, (roundtrip_root,));
    assert_eq!(text(env, roundtrip_text), "中文");
    let _: () = memory_function(env, "_xmlFree").call_from_host(env, (roundtrip_text,));
    let roundtrip_value: u32 = proc(env, "_xmlGetProp").call_from_host(env, (roundtrip_root, key));
    assert_eq!(text(env, roundtrip_value), "after");
    let _: () = memory_function(env, "_xmlFree").call_from_host(env, (roundtrip_value,));
    let _: () = proc(env, "_xmlFreeDoc").call_from_host(env, (roundtrip,));
    let _: () = memory_function(env, "_xmlFree").call_from_host(env, (buffer,));
    env.mem.free(out.cast());
    env.mem.free(length.cast());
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
    check_xpath(env, doc, root, item);
    let copy: u32 = proc(env, "_xmlCopyNode").call_from_host(env, (root, 1i32));
    assert_ne!(copy, root);
    assert_eq!(word(env, copy, 0), 0);
    assert_eq!(word(env, copy, 4), 1);
    let _: () = proc(env, "_xmlFreeNode").call_from_host(env, (copy,));
    // DOM adoption first detaches a node, clears its document, then assigns
    // its destination. Every direct ARM32 doc/parent read must reflect this.
    let version = cstr(env, "1.0");
    let destination: u32 = proc(env, "_xmlNewDoc").call_from_host(env, (version,));
    let _: () = proc(env, "_xmlUnlinkNode").call_from_host(env, (child,));
    let _: () = proc(env, "_xmlSetTreeDoc").call_from_host(env, (child, 0u32));
    assert_eq!(word(env, child, 32), 0);
    let _: () = proc(env, "_xmlSetTreeDoc").call_from_host(env, (child, destination));
    assert_eq!(word(env, child, 32), destination);
    let _: u32 = proc(env, "_xmlDocSetRootElement").call_from_host(env, (destination, child));
    assert_eq!(word(env, child, 20), destination);
    let moved: u32 = proc(env, "_xmlDocGetRootElement").call_from_host(env, (destination,));
    assert_eq!(moved, child);
    let _: () = proc(env, "_xmlFreeDoc").call_from_host(env, (destination,));
    env.mem.free(crate::mem::MutVoidPtr::from_bits(version));
    let _: () = proc(env, "_xmlFreeDoc").call_from_host(env, (doc,));
    assert!(FREED.load(Ordering::SeqCst) >= 8);
    let _: u32 = proc(env, "_xmlDeregisterNodeDefault").call_from_host(env, (old,));
    for p in [input, key, value, name] {
        env.mem.free(crate::mem::MutVoidPtr::from_bits(p));
    }
    eprintln!("[CI-XML-TREE-ABI-TEST] native iOS27 parser, ARM32 document/node/attribute/namespace layouts, Unicode content, identity, private data, mutation, unlink/relink, copies and destruction callbacks passed");
}

fn memory_function(env: &mut Environment, name: &str) -> GuestFunction {
    let (_, constant) = crate::dyld::search_host_dylibs(|d| d.constant_exports, name)
        .expect("libxml allocator must be a data export");
    let factory = match constant {
        crate::dyld::HostConstant::Custom(factory) => *factory,
        _ => panic!("allocator data export must hold a function"),
    };
    let pointer = factory(env);
    let again = factory(env);
    assert_eq!(pointer.to_bits(), again.to_bits());
    let code: u32 = env.mem.read(pointer.cast());
    GuestFunction::from_addr_with_thumb_bit(code)
}
fn check_memory_variables(env: &mut Environment) {
    // Test the native C indirection too: these names are DATA in libxml2.
    unsafe {
        let pointer = touchHLE_libxml2_wrapper::xmlMalloc(16).cast::<u8>();
        assert!(!pointer.is_null());
        for i in 0..16 {
            pointer.add(i).write(i as u8);
        }
        let pointer = touchHLE_libxml2_wrapper::xmlRealloc(pointer.cast(), 64).cast::<u8>();
        assert!(!pointer.is_null());
        for i in 0..16 {
            assert_eq!(pointer.add(i).read(), i as u8);
        }
        touchHLE_libxml2_wrapper::xmlFree(pointer.cast());
        let pointer = touchHLE_libxml2_wrapper::xmlMallocAtomic(8);
        assert!(!pointer.is_null());
        touchHLE_libxml2_wrapper::xmlFree(pointer);
        let text = b"native XML allocator\0";
        let copy = touchHLE_libxml2_wrapper::xmlMemStrdup(text.as_ptr().cast());
        assert!(!copy.is_null());
        assert_eq!(
            std::ffi::CStr::from_ptr(copy).to_bytes(),
            &text[..text.len() - 1]
        );
        touchHLE_libxml2_wrapper::xmlFree(copy.cast());
    }
    let pointer: u32 = memory_function(env, "_xmlMalloc").call_from_host(env, (16u32,));
    assert_ne!(pointer, 0);
    for i in 0..16 {
        env.mem.write(MutPtr::<u8>::from_bits(pointer + i), i as u8);
    }
    let pointer: u32 = memory_function(env, "_xmlRealloc").call_from_host(env, (pointer, 128u32));
    for i in 0..16 {
        assert_eq!(
            env.mem.read(ConstPtr::<u8>::from_bits(pointer + i)),
            i as u8
        );
    }
    let _: () = memory_function(env, "_xmlFree").call_from_host(env, (pointer,));
    let pointer: u32 = memory_function(env, "_xmlMallocAtomic").call_from_host(env, (8u32,));
    assert_ne!(pointer, 0);
    let _: () = memory_function(env, "_xmlFree").call_from_host(env, (pointer,));
    let source = cstr(env, "guest XML allocator");
    let duplicate: u32 = memory_function(env, "_xmlMemStrdup").call_from_host(env, (source,));
    assert_eq!(text(env, duplicate), "guest XML allocator");
    let _: () = memory_function(env, "_xmlFree").call_from_host(env, (duplicate,));
    env.mem.free(crate::mem::MutVoidPtr::from_bits(source));
    eprintln!("[CI-XML-MEMORY-ABI-TEST] native iOS27 C allocator-pointer dispatch and shared ARM32 data exports, malloc/atomic/realloc/strdup/free ownership passed");
}

fn check_xpath(env: &mut Environment, doc: u32, root: u32, item: u32) {
    let context: u32 = proc(env, "_xmlXPathNewContext").call_from_host(env, (doc,));
    assert_eq!(word(env, context, 0), doc);
    // This is the public field write used by original DOM implementations.
    env.mem.write(MutPtr::<u32>::from_bits(context + 4), root);
    let prefix = cstr(env, "x");
    let uri = cstr(env, "urn:bridge");
    let rc: i32 = proc(env, "_xmlXPathRegisterNs").call_from_host(env, (context, prefix, uri));
    assert_eq!(rc, 0);
    for (expression, kind) in [
        ("./x:item", 1u32),
        ("count(./*)", 3u32),
        ("string(./x:item)", 4u32),
        ("boolean(./x:item)", 2u32),
    ] {
        let expression = cstr(env, expression);
        let result: u32 =
            proc(env, "_xmlXPathEvalExpression").call_from_host(env, (expression, context));
        assert_ne!(result, 0);
        assert_eq!(word(env, result, 0), kind);
        match kind {
            1 => {
                let set = word(env, result, 4);
                assert_eq!(word(env, set, 0), 1);
                let values = word(env, set, 8);
                assert_eq!(word(env, values, 0), item);
            }
            2 => assert_eq!(word(env, result, 8), 1),
            3 => {
                let bytes = env.mem.bytes_at(ConstPtr::from_bits(result + 12), 8);
                assert_eq!(f64::from_le_bytes(bytes.try_into().unwrap()), 3.0);
            }
            4 => assert_eq!(text(env, word(env, result, 20)), "中文"),
            _ => unreachable!(),
        }
        let _: () = proc(env, "_xmlXPathFreeObject").call_from_host(env, (result,));
        env.mem.free(crate::mem::MutVoidPtr::from_bits(expression));
    }
    let expression = cstr(env, "./next");
    let compiled: u32 = proc(env, "_xmlXPathCompile").call_from_host(env, (expression,));
    let result: u32 = proc(env, "_xmlXPathCompiledEval").call_from_host(env, (compiled, context));
    let set = word(env, result, 4);
    assert_eq!(word(env, set, 0), 1);
    let _: () = proc(env, "_xmlXPathFreeObject").call_from_host(env, (result,));
    let _: () = proc(env, "_xmlXPathFreeCompExpr").call_from_host(env, (compiled,));
    let namespaces = cstr(env, "namespace::*");
    let result: u32 = proc(env, "_xmlXPathEval").call_from_host(env, (namespaces, context));
    let set = word(env, result, 4);
    let count = word(env, set, 0);
    assert!(count >= 2);
    let values = word(env, set, 8);
    for i in 0..count {
        let ns = word(env, values, i * 4);
        assert_eq!(word(env, ns, 4), 18);
        assert!(!text(env, word(env, ns, 8)).is_empty());
    }
    let _: () = proc(env, "_xmlXPathFreeObject").call_from_host(env, (result,));
    env.mem.free(crate::mem::MutVoidPtr::from_bits(namespaces));
    let _: () = proc(env, "_xmlXPathFreeContext").call_from_host(env, (context,));
    for p in [expression, prefix, uri] {
        env.mem.free(crate::mem::MutVoidPtr::from_bits(p));
    }
    eprintln!("[CI-XML-XPATH-ABI-TEST] native iOS27 directly written context node, relative and compiled XPath, namespaced selection, node-set identity, ARM32 number/boolean/string layouts and destruction passed");
}
