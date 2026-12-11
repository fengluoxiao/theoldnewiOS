//! Dynamic data lookup returns storage, agrees with imports, and caches identity.
use crate::{
    abi::CallFromHost,
    mem::{MutPtr, MutVoidPtr},
    objc::{id, msg, nil},
    Environment,
};
fn text(env: &mut Environment, value: &str) -> MutPtr<u8> {
    let pointer = env.mem.alloc((value.len() + 1) as u32).cast::<u8>();
    env.mem
        .bytes_at_mut(pointer, value.len() as u32)
        .copy_from_slice(value.as_bytes());
    env.mem.write(pointer + value.len() as u32, 0u8);
    pointer
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let open = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dlopen")
        .unwrap();
    let lookup = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dlsym")
        .unwrap();
    let close = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_dlclose")
        .unwrap();
    let path = text(
        env,
        "/System/Library/Frameworks/Security.framework/Security",
    );
    let handle: MutVoidPtr = open.call_from_host(env, (path.cast_const(), 1i32));
    assert!(!handle.is_null());
    let global = MutVoidPtr::from_bits((-2i32) as u32);
    for name in [
        "kSecClassGenericPassword",
        "kSecRandomDefault",
        "UIWindowLevelNormal",
    ] {
        let symbol = text(env, name);
        let native_name = format!("_{name}");
        let scope = if name == "UIWindowLevelNormal" {
            global
        } else {
            handle
        };
        let pointer: MutVoidPtr = lookup.call_from_host(env, (scope, symbol.cast_const()));
        assert!(!pointer.is_null(), "missing {name}");
        let repeated: MutVoidPtr = lookup.call_from_host(env, (global, symbol.cast_const()));
        assert_eq!(pointer, repeated);
        let imported = crate::dyld::ci_import_data(env, &native_name);
        assert_eq!(pointer.cast_const(), imported);
        match name {
            "kSecClassGenericPassword" => {
                let value: id = env.mem.read(pointer.cast());
                assert_ne!(value, nil);
                assert_ne!(value.to_bits(), pointer.to_bits());
                let length: u32 = msg![env; value length];
                assert!(length > 0);
            }
            "kSecRandomDefault" => assert_eq!(env.mem.read(pointer.cast::<u32>()), 0),
            "UIWindowLevelNormal" => assert_eq!(env.mem.read(pointer.cast::<f32>()), 0.0),
            _ => unreachable!(),
        }
        env.mem.free(symbol.cast());
    }
    let symbol = text(env, "malloc");
    let found: MutVoidPtr = lookup.call_from_host(env, (global, symbol.cast_const()));
    let expected = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_malloc")
        .unwrap();
    assert_eq!(found.to_bits(), expected.addr_with_thumb_bit());
    env.mem.free(symbol.cast());
    let symbol = text(env, "OldNewiOS_unexported_data_symbol");
    let missing: MutVoidPtr = lookup.call_from_host(env, (global, symbol.cast_const()));
    assert!(missing.is_null());
    env.mem.free(symbol.cast());
    let core_path = text(
        env,
        "/System/Library/Frameworks/CoreText.framework/CoreText",
    );
    let core: MutVoidPtr = open.call_from_host(env, (core_path.cast_const(), 1i32));
    assert!(!core.is_null());
    for (name, expected) in [
        (
            "kCTFontDescriptorTextStyleAttribute",
            "NSCTFontUIUsageAttribute",
        ),
        ("kCTFontDescriptorTextStyleBlack", "CTFontBlackUsage"),
        ("kCTFontDescriptorTextStyleBody", "UICTFontUsageBody"),
        ("kCTFontDescriptorTextStyleCallout", "UICTFontUsageCallout"),
        (
            "kCTFontDescriptorTextStyleCaption1",
            "UICTFontUsageCaption1",
        ),
        (
            "kCTFontDescriptorTextStyleCaption2",
            "UICTFontUsageCaption2",
        ),
        (
            "kCTFontDescriptorTextStyleEmphasized",
            "CTFontEmphasizedUsage",
        ),
        (
            "kCTFontDescriptorTextStyleEmphasizedBody",
            "UICTFontUsageEmphasizedBody",
        ),
        (
            "kCTFontDescriptorTextStyleEmphasizedCaption1",
            "UICTFontUsageEmphasizedCaption1",
        ),
        (
            "kCTFontDescriptorTextStyleEmphasizedCaption2",
            "UICTFontUsageEmphasizedCaption2",
        ),
        (
            "kCTFontDescriptorTextStyleEmphasizedFootnote",
            "UICTFontUsageEmphasizedFootnote",
        ),
        (
            "kCTFontDescriptorTextStyleEmphasizedItalicBody",
            "UICTFontUsageEmphasizedItalicBody",
        ),
        (
            "kCTFontDescriptorTextStyleEmphasizedOblique",
            "CTFontEmphasizedObliqueUsage",
        ),
        (
            "kCTFontDescriptorTextStyleEmphasizedSubheadline",
            "UICTFontUsageEmphasizedSubheadline",
        ),
        (
            "kCTFontDescriptorTextStyleFootnote",
            "UICTFontUsageFootnote",
        ),
        (
            "kCTFontDescriptorTextStyleHeadline1",
            "UICTFontUsageHeadline1",
        ),
        (
            "kCTFontDescriptorTextStyleHeadline2",
            "UICTFontUsageHeadline2",
        ),
        (
            "kCTFontDescriptorTextStyleHeadline3",
            "UICTFontUsageHeadline3",
        ),
        ("kCTFontDescriptorTextStyleHeavy", "CTFontHeavyUsage"),
        (
            "kCTFontDescriptorTextStyleItalicBody",
            "UICTFontUsageItalicBody",
        ),
        ("kCTFontDescriptorTextStyleLight", "CTFontLightUsage"),
        ("kCTFontDescriptorTextStyleMedium", "CTFontMediumUsage"),
        ("kCTFontDescriptorTextStyleOblique", "CTFontObliqueUsage"),
        ("kCTFontDescriptorTextStyleRegular", "CTFontRegularUsage"),
        ("kCTFontDescriptorTextStyleSemibold", "CTFontDemiUsage"),
        (
            "kCTFontDescriptorTextStyleShortBody",
            "UICTFontUsageShortBody",
        ),
        (
            "kCTFontDescriptorTextStyleShortCaption1",
            "UICTFontUsageShortCaption1",
        ),
        (
            "kCTFontDescriptorTextStyleShortCaption2",
            "UICTFontUsageShortCaption2",
        ),
        (
            "kCTFontDescriptorTextStyleShortEmphasizedBody",
            "UICTFontUsageEmphasizedShortBody",
        ),
        (
            "kCTFontDescriptorTextStyleShortEmphasizedCaption1",
            "UICTFontUsageShortEmphasizedCaption1",
        ),
        (
            "kCTFontDescriptorTextStyleShortEmphasizedCaption2",
            "UICTFontUsageShortEmphasizedCaption2",
        ),
        (
            "kCTFontDescriptorTextStyleShortEmphasizedFootnote",
            "UICTFontUsageShortEmphasizedFootnote",
        ),
        (
            "kCTFontDescriptorTextStyleShortEmphasizedSubheadline",
            "UICTFontUsageShortEmphasizedSubheadline",
        ),
        (
            "kCTFontDescriptorTextStyleShortFootnote",
            "UICTFontUsageShortFootnote",
        ),
        (
            "kCTFontDescriptorTextStyleShortSubheadline",
            "UICTFontUsageShortSubheadline",
        ),
        (
            "kCTFontDescriptorTextStyleSubheadline",
            "UICTFontUsageSubheadline",
        ),
        ("kCTFontDescriptorTextStyleThin", "CTFontThinUsage"),
        (
            "kCTFontDescriptorTextStyleThinAlways",
            "CTFontTextStyleThin",
        ),
        (
            "kCTFontDescriptorTextStyleUltraLight",
            "CTFontUltraLightUsage",
        ),
        (
            "kCTFontDescriptorTextStyleUltraLightAlways",
            "CTFontTextStyleUltraLight",
        ),
    ] {
        let symbol = text(env, name);
        let pointer: MutVoidPtr = lookup.call_from_host(env, (core, symbol.cast_const()));
        assert!(!pointer.is_null(), "missing CoreText style {name}");
        let global_pointer: MutVoidPtr = lookup.call_from_host(env, (global, symbol.cast_const()));
        assert_eq!(pointer, global_pointer);
        let value: id = env.mem.read(pointer.cast());
        assert_ne!(value, nil);
        assert_eq!(
            crate::frameworks::foundation::ns_string::to_rust_string(env, value),
            expected
        );
        let imported = crate::dyld::ci_import_data(env, &format!("_{name}"));
        assert_eq!(pointer.cast_const(), imported);
        env.mem.free(symbol.cast());
    }
    let closed: i32 = close.call_from_host(env, (core,));
    assert_eq!(closed, 0);
    env.mem.free(core_path.cast());
    let result: i32 = close.call_from_host(env, (handle,));
    assert_eq!(result, 0);
    env.mem.free(path.cast());
    *env.cpu.regs_mut() = regs;
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-DYNAMIC-DATA-TEST] passed NSString global storage, NULL-valued data, numeric data, static/dynamic identity, repeated lookup, functions and unknown-symbol rejection");
}
