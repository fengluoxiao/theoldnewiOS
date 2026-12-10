//! Actual Darwin interface data must survive ARM32 linked-list translation.
use crate::{
    abi::CallFromHost,
    libc::ifaddrs::{if_nameindex, ifaddrs},
    mem::{ConstPtr, MutPtr},
    Environment,
};
use std::{collections::HashSet, ffi::CStr};
unsafe fn host_address(pointer: *const ::libc::sockaddr) -> Vec<u8> {
    if pointer.is_null() {
        Vec::new()
    } else {
        std::slice::from_raw_parts(pointer.cast(), usize::from((*pointer).sa_len).max(2)).to_vec()
    }
}
fn guest_address(env: &Environment, pointer: u32) -> Vec<u8> {
    if pointer == 0 {
        return Vec::new();
    }
    let pointer = ConstPtr::<u8>::from_bits(pointer);
    env.mem
        .bytes_at(pointer, u32::from(env.mem.read(pointer)).max(2))
        .to_vec()
}
pub(crate) fn run(env: &mut Environment) {
    let registers = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    assert_eq!(std::mem::size_of::<ifaddrs>(), 28);
    assert_eq!(std::mem::size_of::<if_nameindex>(), 8);
    let mut native = std::ptr::null_mut();
    assert_eq!(unsafe { ::libc::getifaddrs(&mut native) }, 0);
    let mut expected = Vec::new();
    let mut cursor = native;
    while !cursor.is_null() {
        let host = unsafe { &*cursor };
        expected.push((
            unsafe { CStr::from_ptr(host.ifa_name) }
                .to_str()
                .unwrap()
                .to_string(),
            host.ifa_flags,
            unsafe { host_address(host.ifa_addr) },
            unsafe { host_address(host.ifa_netmask) },
            unsafe { host_address(host.ifa_dstaddr) },
        ));
        cursor = host.ifa_next;
    }
    unsafe { ::libc::freeifaddrs(native) };
    let enumerate = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_getifaddrs")
        .unwrap();
    let free = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_freeifaddrs")
        .unwrap();
    let by_name = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_if_nametoindex")
        .unwrap();
    let by_index = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_if_indextoname")
        .unwrap();
    let names = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_if_nameindex")
        .unwrap();
    let free_names = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_if_freenameindex")
        .unwrap();
    let format = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_link_ntoa")
        .unwrap();
    let out = env.mem.alloc_and_write(MutPtr::<ifaddrs>::null());
    let result: i32 = enumerate.call_from_host(env, (out,));
    assert_eq!(result, 0);
    let head: MutPtr<ifaddrs> = env.mem.read(out);
    assert!(!head.is_null());
    let result: i32 = enumerate.call_from_host(env, (out,));
    assert_eq!(result, 0);
    let second: MutPtr<ifaddrs> = env.mem.read(out);
    assert_ne!(head, second);
    let buffer = env.mem.alloc(24).cast::<u8>();
    let payload = buffer + 4;
    let mut actual = Vec::new();
    let mut seen = HashSet::new();
    let mut node = head;
    while !node.is_null() {
        assert!(
            seen.insert(node.to_bits()) && seen.len() < 4096,
            "Interface-list cycle or invalid size"
        );
        let item: ifaddrs = env.mem.read(node);
        let name = env.mem.cstr_at_utf8(item.ifa_name).unwrap().to_string();
        actual.push((
            name.clone(),
            item.ifa_flags,
            guest_address(env, item.ifa_addr),
            guest_address(env, item.ifa_netmask),
            guest_address(env, item.ifa_broadaddr),
        ));
        assert_eq!(
            item.ifa_data, 0,
            "Opaque native pointers must not enter guest memory"
        );
        let native_name = std::ffi::CString::new(name.as_str()).unwrap();
        let expected_index = unsafe { ::libc::if_nametoindex(native_name.as_ptr()) };
        let index: u32 = by_name.call_from_host(env, (item.ifa_name,));
        assert_eq!(index, expected_index);
        assert_ne!(index, 0);
        env.mem.bytes_at_mut(buffer, 24).fill(0xa5);
        let found: MutPtr<u8> = by_index.call_from_host(env, (index, payload));
        assert_eq!(found, payload);
        assert_eq!(env.mem.cstr_at_utf8(payload.cast_const()).unwrap(), name);
        let bytes = env.mem.bytes_at(buffer, 24);
        assert_eq!(&bytes[..4], &[0xa5; 4]);
        assert_eq!(&bytes[20..], &[0xa5; 4]);
        if item.ifa_addr != 0 && env.mem.read(ConstPtr::<u8>::from_bits(item.ifa_addr) + 1) == 18 {
            let text: ConstPtr<u8> =
                format.call_from_host(env, (ConstPtr::<u8>::from_bits(item.ifa_addr),));
            assert!(!text.is_null());
            assert!(!env.mem.cstr_at_utf8(text).unwrap().is_empty());
        }
        node = item.ifa_next;
    }
    assert_eq!(
        actual, expected,
        "Guest interface addresses/flags/names differ from native iOS27"
    );
    let _: () = free.call_from_host(env, (head,));
    let _: () = free.call_from_host(env, (second,));
    let list: MutPtr<if_nameindex> = names.call_from_host(env, ());
    assert!(!list.is_null());
    let mut count = 0u32;
    loop {
        let item: if_nameindex = env.mem.read(list + count);
        if item.if_index == 0 {
            assert!(item.if_name.is_null());
            break;
        }
        let index: u32 = by_name.call_from_host(env, (item.if_name,));
        assert_eq!(index, item.if_index);
        count += 1;
        assert!(count < 4096);
    }
    assert!(count > 0);
    let _: () = free_names.call_from_host(env, (list,));
    let result: i32 = enumerate.call_from_host(env, (MutPtr::<MutPtr<ifaddrs>>::null(),));
    assert_eq!(result, -1);
    let failed: MutPtr<u8> = by_index.call_from_host(env, (0u32, payload));
    assert!(failed.is_null());
    env.mem.free(buffer.cast());
    env.mem.free(out.cast());
    *env.cpu.regs_mut() = registers;
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-IFADDRS-TEST] passed native iOS27 interface/IPv4/IPv6/link snapshots, ARM32 records, independent ownership, index/name roundtrip, link text, output guards and invalid arguments");
}
