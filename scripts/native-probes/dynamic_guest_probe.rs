//! Parse a small Mach-O fixture and execute its exported Thumb code in the interpreter.
use crate::{
    abi::{CallFromHost, GuestFunction},
    mach_o::MachO,
    mem::MutVoidPtr,
    Environment,
};
fn put(bytes: &mut [u8], offset: usize, value: u32) {
    bytes[offset..offset + 4].copy_from_slice(&value.to_le_bytes());
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    verify_handles(env);
    let mut bytes = vec![0u8; 768];
    for (i, value) in [0xfeedface, 12, 9, 6, 2, 148, 0].into_iter().enumerate() {
        put(&mut bytes, 4 * i, value);
    }
    put(&mut bytes, 28, 1);
    put(&mut bytes, 32, 124);
    bytes[36..42].copy_from_slice(b"__TEXT");
    for (offset, value) in [
        (52, 0),
        (56, 4096),
        (60, 0),
        (64, 768),
        (68, 7),
        (72, 5),
        (76, 1),
        (80, 0),
    ] {
        put(&mut bytes, offset, value);
    }
    bytes[84..90].copy_from_slice(b"__text");
    bytes[100..106].copy_from_slice(b"__TEXT");
    for (offset, value) in [
        (116, 0x100),
        (120, 0x30),
        (124, 0x100),
        (128, 1),
        (140, 0x80000400),
    ] {
        put(&mut bytes, offset, value);
    }
    for (offset, value) in [(152, 2), (156, 24), (160, 0x140), (164, 5), (168, 0x190)] {
        put(&mut bytes, offset, value);
    }
    // Static two-instruction test fixture: movs r0,#37; bx lr. These bytes
    // are interpreted, never mapped as executable host code or translated.
    bytes[0x100..0x104].copy_from_slice(&[0x25, 0x20, 0x70, 0x47]);
    put(&mut bytes, 0x110, 0x1234abcd);
    // push {r4,lr}; blx r2; pop {r4,pc}: dlsym's actual guest caller
    // remains inside this image rather than a host test trampoline.
    bytes[0x120..0x126].copy_from_slice(&[0x10, 0xb5, 0x90, 0x47, 0x10, 0xbd]);
    let mut strings = vec![0u8];
    for (i, (name, kind, address, desc)) in [
        ("_OldNewiOSGuestCode", 0x0fu8, 0x100u32, 8u16),
        ("_OldNewiOSGuestData", 0x0f, 0x110, 0),
        ("_OldNewiOSGuestLocal", 0x0e, 0x114, 0),
        ("_OldNewiOSGuestPrivate", 0x1f, 0x118, 0),
        ("_malloc", 0x0f, 0x100, 8),
    ]
    .into_iter()
    .enumerate()
    {
        let entry = 0x140 + i * 12;
        put(&mut bytes, entry, strings.len() as u32);
        bytes[entry + 4] = kind;
        bytes[entry + 5] = 1;
        bytes[entry + 6..entry + 8].copy_from_slice(&desc.to_le_bytes());
        put(&mut bytes, entry + 8, address);
        strings.extend_from_slice(name.as_bytes());
        strings.push(0);
    }
    put(&mut bytes, 172, strings.len() as u32);
    bytes[0x190..0x190 + strings.len()].copy_from_slice(&strings);
    let base = env.mem.alloc(4096);
    env.mem.free(base);
    let image = MachO::load_from_bytes(
        &bytes,
        &mut env.mem,
        "OldNewiOSExportFixture".into(),
        base.to_bits(),
    )
    .unwrap();
    env.cpu.invalidate_cache_range(base.to_bits(), 4096);
    assert_eq!(image.dynamic_exports.len(), 3);
    assert_eq!(image.exported_symbols.len(), 5);
    assert_eq!(
        image.dynamic_exports["_OldNewiOSGuestCode"],
        base.to_bits() + 0x101
    );
    let original_count = env.bins.len();
    env.bins.push(image);
    let lookup = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dlsym")
        .unwrap();
    let global = MutVoidPtr::from_bits((-2i32) as u32);
    let main_only = MutVoidPtr::from_bits((-5i32) as u32);
    let mut found_code = MutVoidPtr::null();
    for (name, expected) in [
        ("OldNewiOSGuestCode", base.to_bits() + 0x101),
        ("OldNewiOSGuestData", base.to_bits() + 0x110),
        ("OldNewiOSGuestLocal", 0),
        ("OldNewiOSGuestPrivate", 0),
    ] {
        let symbol = env.mem.alloc_and_write_cstr(name.as_bytes());
        let pointer: MutVoidPtr = lookup.call_from_host(env, (global, symbol.cast_const()));
        assert_eq!(pointer.to_bits(), expected);
        let scoped: MutVoidPtr = lookup.call_from_host(env, (main_only, symbol.cast_const()));
        assert!(scoped.is_null());
        if name == "OldNewiOSGuestCode" {
            found_code = pointer;
        }
        if name == "OldNewiOSGuestData" {
            assert_eq!(env.mem.read(pointer.cast::<u32>()), 0x1234abcdu32);
        }
        env.mem.free(symbol.cast());
    }
    let value: u32 =
        GuestFunction::from_addr_with_thumb_bit(found_code.to_bits()).call_from_host(env, ());
    assert_eq!(value, 37);
    let symbol = env.mem.alloc_and_write_cstr(b"malloc");
    let hidden: MutVoidPtr = lookup.call_from_host(env, (main_only, symbol.cast_const()));
    assert!(hidden.is_null());
    env.mem.free(symbol.cast());
    verify_scopes(env, &bytes, base.to_bits(), lookup);
    env.bins.pop();
    assert_eq!(env.bins.len(), original_count);
    env.mem.free(base);
    *env.cpu.regs_mut() = regs;
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-DYNAMIC-GUEST-TEST] native iOS27 parsed Mach-O public code/data, original Thumb execution, private/local exclusion and main-only scope passed");
}

fn verify_scopes(env: &mut Environment, bytes: &[u8], caller_base: u32, lookup: GuestFunction) {
    let caller = env.bins.len() - 1;
    let call = GuestFunction::from_addr_with_thumb_bit(caller_base + 0x121);
    let self_scope = MutVoidPtr::from_bits((-3i32) as u32);
    let next = MutVoidPtr::from_bits((-1i32) as u32);
    let global = MutVoidPtr::from_bits((-2i32) as u32);
    let lookup_bits = lookup.addr_with_thumb_bit();
    let malloc = env.mem.alloc_and_write_cstr(b"malloc");
    let wrapper: MutVoidPtr =
        call.call_from_host(env, (self_scope, malloc.cast_const(), lookup_bits));
    assert_eq!(wrapper.to_bits(), caller_base + 0x101);
    let host: MutVoidPtr = call.call_from_host(env, (next, malloc.cast_const(), lookup_bits));
    assert!(!host.is_null());
    assert_ne!(host, wrapper);
    let allocation: MutVoidPtr =
        GuestFunction::from_addr_with_thumb_bit(host.to_bits()).call_from_host(env, (16u32,));
    assert!(!allocation.is_null());
    env.mem.free(allocation);
    // A dependency graph with an unrelated earlier image, a transitive edge,
    // and a cycle must not turn NEXT into a flat search or recurse forever.
    let mut dependent_bytes = bytes.to_vec();
    let offset = dependent_bytes
        .windows(8)
        .position(|b| b == b"_malloc\0")
        .unwrap();
    dependent_bytes[offset..offset + 7].copy_from_slice(b"_Unused");
    let mut bases = Vec::new();
    for name in [
        "UnrelatedScopeFixture",
        "FirstScopeDependency",
        "SecondScopeDependency",
    ] {
        let base = env.mem.alloc(4096);
        env.mem.free(base);
        let image =
            MachO::load_from_bytes(&dependent_bytes, &mut env.mem, name.into(), base.to_bits())
                .unwrap();
        env.bins.push(image);
        bases.push(base);
    }
    env.bins[caller]
        .dynamic_libraries
        .push("/fixtures/FirstScopeDependency".into());
    env.bins[caller + 2]
        .dynamic_libraries
        .push("/fixtures/SecondScopeDependency".into());
    env.bins[caller + 3]
        .dynamic_libraries
        .push("OldNewiOSExportFixture".into());
    let symbol = env.mem.alloc_and_write_cstr(b"OldNewiOSGuestCode");
    let own: MutVoidPtr = call.call_from_host(env, (self_scope, symbol.cast_const(), lookup_bits));
    assert_eq!(own.to_bits(), caller_base + 0x101);
    let dependency: MutVoidPtr = call.call_from_host(env, (next, symbol.cast_const(), lookup_bits));
    assert_eq!(dependency.to_bits(), bases[1].to_bits() + 0x101);
    let flat: MutVoidPtr = call.call_from_host(env, (global, symbol.cast_const(), lookup_bits));
    assert_eq!(flat, own);
    // Only the second, transitive dependency exports this symbol.
    env.bins[caller + 3]
        .dynamic_exports
        .insert("_TransitiveScopeValue".into(), bases[2].to_bits() + 0x110);
    let transitive = env.mem.alloc_and_write_cstr(b"TransitiveScopeValue");
    let pointer: MutVoidPtr =
        call.call_from_host(env, (next, transitive.cast_const(), lookup_bits));
    assert_eq!(pointer.to_bits(), bases[2].to_bits() + 0x110);
    let unknown: MutVoidPtr = lookup.call_from_host(env, (next, symbol.cast_const()));
    assert!(unknown.is_null());
    let open = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dlopen")
        .unwrap();
    let close = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dlclose")
        .unwrap();
    let path = env.mem.alloc_and_write_cstr(b"FirstScopeDependency");
    let handle: MutVoidPtr = open.call_from_host(env, (path.cast_const(), 1i32));
    assert!(
        !handle.is_null(),
        "dlopen must recognize already loaded guest images"
    );
    let direct: MutVoidPtr = lookup.call_from_host(env, (handle, symbol.cast_const()));
    assert_eq!(direct.to_bits(), bases[1].to_bits() + 0x101);
    let value: u32 =
        GuestFunction::from_addr_with_thumb_bit(direct.to_bits()).call_from_host(env, ());
    assert_eq!(value, 37);
    let inherited: MutVoidPtr = lookup.call_from_host(env, (handle, transitive.cast_const()));
    assert_eq!(inherited.to_bits(), bases[2].to_bits() + 0x110);
    assert_eq!(env.mem.read(inherited.cast::<u32>()), 0x1234abcdu32);
    env.bins[caller + 1]
        .dynamic_exports
        .insert("_UnrelatedScopeValue".into(), bases[0].to_bits() + 0x110);
    let unrelated = env.mem.alloc_and_write_cstr(b"UnrelatedScopeValue");
    let missing: MutVoidPtr = lookup.call_from_host(env, (handle, unrelated.cast_const()));
    assert!(
        missing.is_null(),
        "a specific image handle must not expose unrelated guest exports"
    );
    let result: i32 = close.call_from_host(env, (handle,));
    assert_eq!(result, 0);
    let stale: MutVoidPtr = lookup.call_from_host(env, (handle, symbol.cast_const()));
    assert!(stale.is_null());
    env.mem.free(path.cast());
    env.mem.free(unrelated.cast());
    env.mem.free(malloc.cast());
    env.mem.free(symbol.cast());
    env.mem.free(transitive.cast());
    for base in bases.into_iter().rev() {
        env.bins.pop();
        env.mem.free(base);
    }
    env.bins[caller].dynamic_libraries.pop();
    eprintln!("[CI-DYNAMIC-SCOPE-TEST] native iOS27 guest-caller SELF/NEXT, host wrapper collision, dependency/transitive/cycle order, unrelated exclusion and unknown caller rejection passed");
}

fn verify_handles(env: &mut Environment) {
    let open = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dlopen")
        .unwrap();
    let close = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dlclose")
        .unwrap();
    let lookup = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dlsym")
        .unwrap();
    let path = env
        .mem
        .alloc_and_write_cstr(b"/System/Library/Frameworks/Security.framework/Security");
    let first: MutVoidPtr = open.call_from_host(env, (path.cast_const(), 1i32));
    let second: MutVoidPtr = open.call_from_host(env, (path.cast_const(), 1i32));
    assert!(!first.is_null());
    assert_eq!(first, second);
    assert_ne!(first.to_bits(), path.to_bits());
    // A valid path string itself was never an opened handle.
    let symbol = env.mem.alloc_and_write_cstr(b"kSecClassGenericPassword");
    let forged: MutVoidPtr =
        lookup.call_from_host(env, (path.cast::<std::ffi::c_void>(), symbol.cast_const()));
    assert!(forged.is_null());
    env.mem.bytes_at_mut(path, 40).fill(b'X');
    env.mem.free(path.cast());
    let address: MutVoidPtr = lookup.call_from_host(env, (first, symbol.cast_const()));
    assert!(!address.is_null());
    let result: i32 = close.call_from_host(env, (first,));
    assert_eq!(result, 0);
    let still_open: MutVoidPtr = lookup.call_from_host(env, (second, symbol.cast_const()));
    assert_eq!(still_open, address);
    let result: i32 = close.call_from_host(env, (second,));
    assert_eq!(result, 0);
    let stale: MutVoidPtr = lookup.call_from_host(env, (first, symbol.cast_const()));
    assert!(stale.is_null());
    let result: i32 = close.call_from_host(env, (first,));
    assert_eq!(result, -1);
    let path = env
        .mem
        .alloc_and_write_cstr(b"/System/Library/Frameworks/Security.framework/Security");
    let reopened: MutVoidPtr = open.call_from_host(env, (path.cast_const(), 1i32));
    assert_ne!(reopened, first);
    let result: i32 = close.call_from_host(env, (reopened,));
    assert_eq!(result, 0);
    env.mem.free(path.cast());
    env.mem.free(symbol.cast());
    eprintln!("[CI-DYNAMIC-HANDLE-TEST] native iOS27 caller buffer reuse/free, repeated open references, final close, stale/forged rejection and reopen identity passed");
}
