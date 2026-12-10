/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Native Darwin interface enumeration, translated into owned ARM32 records.
use crate::{
    dyld::FunctionExports,
    export_c_func,
    libc::errno::{set_errno, EFAULT, EINVAL, EIO, ENOMEM},
    mem::{ConstPtr, MutPtr, MutVoidPtr, SafeRead},
    Environment,
};
use std::{
    collections::HashMap,
    ffi::{CStr, CString},
};

#[allow(non_camel_case_types)]
#[repr(C)]
#[derive(Clone, Copy)]
pub struct ifaddrs {
    pub ifa_next: MutPtr<ifaddrs>,
    pub ifa_name: ConstPtr<u8>,
    pub ifa_flags: u32,
    pub ifa_addr: u32,
    pub ifa_netmask: u32,
    pub ifa_broadaddr: u32,
    pub ifa_data: u32,
}
unsafe impl SafeRead for ifaddrs {}
#[allow(non_camel_case_types)]
#[repr(C)]
#[derive(Clone, Copy)]
pub struct if_nameindex {
    pub if_index: u32,
    pub if_name: ConstPtr<u8>,
}
unsafe impl SafeRead for if_nameindex {}

#[derive(Default)]
pub struct State {
    lists: HashMap<u32, Vec<MutVoidPtr>>,
    names: HashMap<u32, Vec<MutVoidPtr>>,
    link_text: MutPtr<u8>,
}
fn native_error() -> i32 {
    std::io::Error::last_os_error()
        .raw_os_error()
        .unwrap_or(EIO)
}
fn store(
    env: &mut Environment,
    owned: &mut Vec<MutVoidPtr>,
    bytes: &[u8],
) -> Result<MutVoidPtr, i32> {
    let pointer = env.mem.alloc(bytes.len().try_into().map_err(|_| ENOMEM)?);
    if pointer.is_null() {
        return Err(ENOMEM);
    }
    env.mem
        .bytes_at_mut(pointer.cast(), bytes.len() as u32)
        .copy_from_slice(bytes);
    owned.push(pointer);
    Ok(pointer)
}
fn string(
    env: &mut Environment,
    owned: &mut Vec<MutVoidPtr>,
    bytes: &[u8],
) -> Result<ConstPtr<u8>, i32> {
    let mut text = bytes.to_vec();
    text.push(0);
    Ok(store(env, owned, &text)?.cast_const().cast())
}
fn dispose(env: &mut Environment, owned: Vec<MutVoidPtr>) {
    for pointer in owned {
        env.mem.free(pointer);
    }
}
unsafe fn address(
    env: &mut Environment,
    owned: &mut Vec<MutVoidPtr>,
    native: *const ::libc::sockaddr,
) -> Result<u32, i32> {
    if native.is_null() {
        return Ok(0);
    }
    // Darwin sockaddr starts with an 8-bit length and family. Its address
    // payload contains no pointers, so IPv4/IPv6/link records retain their ABI.
    let length = usize::from((*native).sa_len).max(2);
    let bytes = std::slice::from_raw_parts(native.cast::<u8>(), length);
    Ok(store(env, owned, bytes)?.to_bits())
}
struct NativeAddresses(*mut ::libc::ifaddrs);
impl Drop for NativeAddresses {
    fn drop(&mut self) {
        unsafe {
            ::libc::freeifaddrs(self.0);
        }
    }
}
fn getifaddrs(env: &mut Environment, output: MutPtr<MutPtr<ifaddrs>>) -> i32 {
    if output.is_null() {
        set_errno(env, EFAULT);
        return -1;
    }
    env.mem.write(output, MutPtr::null());
    let mut native = std::ptr::null_mut();
    if unsafe { ::libc::getifaddrs(&mut native) } != 0 {
        set_errno(env, native_error());
        return -1;
    }
    let native = NativeAddresses(native);
    let mut owned = Vec::new();
    let result = (|| -> Result<MutPtr<ifaddrs>, i32> {
        let mut cursor = native.0;
        let mut head = MutPtr::<ifaddrs>::null();
        let mut previous = MutPtr::<ifaddrs>::null();
        while !cursor.is_null() {
            let host = unsafe { &*cursor };
            let name = if host.ifa_name.is_null() {
                ConstPtr::null()
            } else {
                string(
                    env,
                    &mut owned,
                    unsafe { CStr::from_ptr(host.ifa_name) }.to_bytes(),
                )?
            };
            let node = ifaddrs {
                ifa_next: MutPtr::null(),
                ifa_name: name,
                ifa_flags: host.ifa_flags,
                ifa_addr: unsafe { address(env, &mut owned, host.ifa_addr)? },
                ifa_netmask: unsafe { address(env, &mut owned, host.ifa_netmask)? },
                ifa_broadaddr: unsafe { address(env, &mut owned, host.ifa_dstaddr)? },
                // Optional, protocol-specific native data is not a portable
                // structure and must never expose a host pointer.
                ifa_data: 0,
            };
            let pointer = store(env, &mut owned, &[0; 28])?.cast::<ifaddrs>();
            env.mem.write(pointer, node);
            if head.is_null() {
                head = pointer;
            }
            if !previous.is_null() {
                let mut prior = env.mem.read(previous);
                prior.ifa_next = pointer;
                env.mem.write(previous, prior);
            }
            previous = pointer;
            cursor = host.ifa_next;
        }
        Ok(head)
    })();
    match result {
        Ok(head) => {
            if !head.is_null() {
                env.libc_state.ifaddrs.lists.insert(head.to_bits(), owned);
            }
            env.mem.write(output, head);
            0
        }
        Err(error) => {
            dispose(env, owned);
            set_errno(env, error);
            -1
        }
    }
}
fn freeifaddrs(env: &mut Environment, head: MutPtr<ifaddrs>) {
    if let Some(owned) = env.libc_state.ifaddrs.lists.remove(&head.to_bits()) {
        dispose(env, owned);
    }
}
fn if_nametoindex(env: &mut Environment, name: ConstPtr<u8>) -> u32 {
    if name.is_null() {
        set_errno(env, EFAULT);
        return 0;
    }
    let Ok(text) = env.mem.cstr_at_utf8(name) else {
        set_errno(env, EINVAL);
        return 0;
    };
    let name = CString::new(text).unwrap();
    let index = unsafe { ::libc::if_nametoindex(name.as_ptr()) };
    if index == 0 {
        set_errno(env, native_error());
    }
    index
}
fn if_indextoname(env: &mut Environment, index: u32, output: MutPtr<u8>) -> MutPtr<u8> {
    if output.is_null() {
        set_errno(env, EFAULT);
        return MutPtr::null();
    }
    let mut buffer = [0i8; 16];
    if unsafe { ::libc::if_indextoname(index, buffer.as_mut_ptr()) }.is_null() {
        set_errno(env, native_error());
        return MutPtr::null();
    }
    let bytes = unsafe { CStr::from_ptr(buffer.as_ptr()) }.to_bytes_with_nul();
    env.mem
        .bytes_at_mut(output, bytes.len() as u32)
        .copy_from_slice(bytes);
    output
}
struct NativeNames(*mut ::libc::if_nameindex);
impl Drop for NativeNames {
    fn drop(&mut self) {
        unsafe {
            ::libc::if_freenameindex(self.0);
        }
    }
}
fn if_nameindex(env: &mut Environment) -> MutPtr<if_nameindex> {
    let native = unsafe { ::libc::if_nameindex() };
    if native.is_null() {
        set_errno(env, native_error());
        return MutPtr::null();
    }
    let native = NativeNames(native);
    let mut owned = Vec::new();
    let result = (|| -> Result<MutPtr<if_nameindex>, i32> {
        let mut count = 0usize;
        while unsafe { (*native.0.add(count)).if_index } != 0 {
            count += 1;
        }
        let length = count
            .checked_add(1)
            .and_then(|n| n.checked_mul(8))
            .ok_or(ENOMEM)?;
        let output = store(env, &mut owned, &vec![0; length])?.cast::<if_nameindex>();
        for i in 0..count {
            let host = unsafe { &*native.0.add(i) };
            let name = string(
                env,
                &mut owned,
                unsafe { CStr::from_ptr(host.if_name) }.to_bytes(),
            )?;
            env.mem.write(
                output + i as u32,
                if_nameindex {
                    if_index: host.if_index,
                    if_name: name,
                },
            );
        }
        Ok(output)
    })();
    match result {
        Ok(pointer) => {
            env.libc_state
                .ifaddrs
                .names
                .insert(pointer.to_bits(), owned);
            pointer
        }
        Err(error) => {
            dispose(env, owned);
            set_errno(env, error);
            MutPtr::null()
        }
    }
}
fn if_freenameindex(env: &mut Environment, pointer: MutPtr<if_nameindex>) {
    if let Some(owned) = env.libc_state.ifaddrs.names.remove(&pointer.to_bits()) {
        dispose(env, owned);
    }
}
#[repr(C, align(8))]
struct LinkAddress([u8; 256]);
extern "C" {
    #[link_name = "link_ntoa"]
    fn native_link_ntoa(address: *const std::ffi::c_void) -> *const ::libc::c_char;
}
fn link_ntoa(env: &mut Environment, address: ConstPtr<u8>) -> ConstPtr<u8> {
    if address.is_null() {
        set_errno(env, EFAULT);
        return ConstPtr::null();
    }
    let length = usize::from(env.mem.read(address));
    if length < 8 {
        set_errno(env, EINVAL);
        return ConstPtr::null();
    }
    let bytes = env.mem.bytes_at(address, length as u32);
    if bytes[1] != 18
        || 8 + usize::from(bytes[5]) + usize::from(bytes[6]) + usize::from(bytes[7]) > length
    {
        set_errno(env, EINVAL);
        return ConstPtr::null();
    }
    let mut native = LinkAddress([0; 256]);
    native.0[..length].copy_from_slice(bytes);
    let text = unsafe { native_link_ntoa(native.0.as_ptr().cast()) };
    if text.is_null() {
        set_errno(env, native_error());
        return ConstPtr::null();
    }
    let bytes = unsafe { CStr::from_ptr(text) }.to_bytes_with_nul().to_vec();
    let output = env.mem.alloc(bytes.len() as u32).cast::<u8>();
    if output.is_null() {
        set_errno(env, ENOMEM);
        return ConstPtr::null();
    }
    env.mem
        .bytes_at_mut(output, bytes.len() as u32)
        .copy_from_slice(&bytes);
    let old = std::mem::replace(&mut env.libc_state.ifaddrs.link_text, output);
    if !old.is_null() {
        env.mem.free(old.cast());
    }
    output.cast_const()
}
pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(getifaddrs(_)),
    export_c_func!(freeifaddrs(_)),
    export_c_func!(if_nametoindex(_)),
    export_c_func!(if_indextoname(_, _)),
    export_c_func!(if_nameindex()),
    export_c_func!(if_freenameindex(_)),
    export_c_func!(link_ntoa(_)),
];
