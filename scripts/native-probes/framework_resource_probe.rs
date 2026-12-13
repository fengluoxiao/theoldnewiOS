//! Real production bundle lookup, isolated localization tables and pixel ABI.
use crate::{
    frameworks::{
        core_graphics::{CGFloat, CGPoint},
        foundation::ns_string,
    },
    mach_o::{MachO, Section, SectionType},
    objc::{id, msg, msg_class, nil, release},
    Environment,
};
use std::collections::HashMap;
pub(crate) fn run(env: &mut Environment) {
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let saved = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let bins = env.bins.len();
    let mut fixtures = Vec::new();
    for (name, expected, class_name) in [("one", "alpha", "UIFont"), ("two", "beta", "UIColor")] {
        let root = env
            .fs
            .home_directory()
            .join(format!("Library/Caches/ci-{name}.framework"));
        env.fs.create_dir_all(&root).unwrap();
        let identifier = format!("org.oldnewios.fixture.{name}");
        let info=format!("<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>CFBundleIdentifier</key><string>{identifier}</string></dict></plist>");
        env.fs
            .write(root.join("Info.plist"), info.as_bytes())
            .unwrap();
        let table=format!("<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>shared-key</key><string>{expected}</string></dict></plist>");
        env.fs
            .write(root.join("Localizable.strings"), table.as_bytes())
            .unwrap();
        let class = env.objc.get_known_class(class_name, &mut env.mem);
        env.bins.push(MachO {
            name: format!("{}/{name}", root.as_str()),
            dynamic_libraries: vec![],
            sections: vec![Section {
                name: "__objc_data".into(),
                addr: class.to_bits(),
                size: 4,
                type_: SectionType::Normal,
                dyld_indirect_symbol_info: None,
            }],
            exported_symbols: HashMap::new(),
            dynamic_exports: HashMap::new(),
            external_relocations: vec![],
            entry_point_pc: None,
            entry_point_is_lc_main: false,
            last_segment_end: 0,
            text_base: 0,
        });
        let identifier = ns_string::from_rust_string(env, identifier);
        // No preceding bundleWithPath: call. The loaded image alone must allow
        // identifier discovery; a class need not be a public exported symbol.
        let bundle: id = msg_class![env;NSBundle bundleWithIdentifier:identifier];
        assert_ne!(bundle, nil);
        let path: id = msg![env;bundle bundlePath];
        assert_eq!(ns_string::to_rust_string(env, path), root.as_str());
        let by_class: id = msg_class![env;NSBundle bundleForClass:class];
        assert_eq!(bundle, by_class);
        fixtures.push((bundle, expected));
        release(env, identifier);
    }
    let key = ns_string::get_static_str(env, "shared-key");
    for _ in 0..3 {
        for &(bundle, expected) in &fixtures {
            let value: id = msg![env;bundle localizedStringForKey:key value:nil table:nil];
            assert_eq!(
                ns_string::to_rust_string(env, value),
                expected,
                "bundle localization tables must not collide"
            );
        }
    }
    env.bins.truncate(bins);
    for (input, language, upper, lower) in [
        ("iı", "tr_TR", "İI", "iı"),
        ("Straße", "de_DE", "STRASSE", "straße"),
    ] {
        let input = ns_string::get_static_str(env, input);
        let language = ns_string::get_static_str(env, language);
        let locale: id = msg_class![env;NSLocale alloc];
        let locale: id = msg![env;locale initWithLocaleIdentifier:language];
        let value: id = msg![env;input uppercaseStringWithLocale:locale];
        assert_eq!(ns_string::to_rust_string(env, value), upper);
        let value: id = msg![env;input lowercaseStringWithLocale:locale];
        assert_eq!(ns_string::to_rust_string(env, value), lower);
        release(env, locale);
    }
    let screen: id = msg_class![env;UIScreen mainScreen];
    let scale: CGFloat = msg![env;screen scale];
    let view: id = msg_class![env;UIView new];
    // Real method calls with dirty upper register bits exercise every
    // bridged BOOL argument's shared decoder, not one application's branch.
    for (raw,expected) in [(0x100u32,false),(0xffff_ff00,false),(0x101,true),(0xffff_ffff,true)] {
        let hidden:bool=crate::abi::GuestArg::from_regs(&[raw]);
        ()=msg![env;view setHidden:hidden];let got:bool=msg![env;view isHidden];assert_eq!(got,expected);
    }
    ()=msg![env;view setHidden:false];
    // ARM32 scalar return registers, with the app's real linked SDK/idiom.
    let legacy = crate::dyld::search_host_dylibs(|d| d.function_exports,"__UIApplicationUsesLegacyUI").unwrap();
    legacy.1.call_from_guest(env);let legacy=env.cpu.regs()[0]&0xff!=0;
    let device:id=msg_class![env;UIDevice currentDevice];let idiom:i32=msg![env;device userInterfaceIdiom];
    let expected=if !legacy{0.4f32}else if idiom==1{0.5}else{0.8};
    let alpha=crate::dyld::search_host_dylibs(|d| d.function_exports,"_UIInterfaceGetContentDisabledAlpha").unwrap();
    alpha.1.call_from_guest(env);let alpha=f32::from_bits(env.cpu.regs()[0]);
    assert_eq!(alpha,expected,"disabled text must not become transparent through a missing float return");
    ()=msg![env;view setAlpha:alpha];let actual:f32=msg![env;view alpha];assert_eq!(actual,expected);
    for (name, operation) in [
        ("_UIRoundToViewScale", 0),
        ("_UIFloorToViewScale", 1),
        ("_UICeilToViewScale", 2),
        ("_UIRoundToScreenScale", 0),
    ] {
        let export = crate::dyld::search_host_dylibs(|d| d.function_exports, name)
            .expect("pixel API must be exported");
        for value in [-32.5f32, -1.2, 0.0, 1.2, 32.5, 320.0] {
            let object = if name == "_UIRoundToScreenScale" {
                screen
            } else {
                view
            };
            env.cpu.regs_mut()[0] = value.to_bits();
            env.cpu.regs_mut()[1] = object.to_bits();
            export.1.call_from_guest(env);
            let expected = match operation {
                1 => (value * scale).floor() / scale,
                2 => (value * scale).ceil() / scale,
                _ => (value * scale).round() / scale,
            };
            assert_eq!(
                f32::from_bits(env.cpu.regs()[0]),
                expected,
                "{name} erased or misaligned geometry"
            );
        }
    }
    let output = env.mem.alloc(16).cast::<u32>();
    for i in 0..4 {
        env.mem.write(output + i, 0xa1b2c3d4u32);
    }
    let point = crate::dyld::search_host_dylibs(|d| d.function_exports, "_UIPointRoundToViewScale")
        .unwrap();
    env.cpu.regs_mut()[0] = (output + 1).to_bits();
    env.cpu.regs_mut()[1] = 1.25f32.to_bits();
    env.cpu.regs_mut()[2] = (-2.75f32).to_bits();
    env.cpu.regs_mut()[3] = view.to_bits();
    point.1.call_from_guest(env);
    let actual: CGPoint = env.mem.read((output + 1).cast());
    assert_eq!({ actual.x }, (1.25f32 * scale).round() / scale);
    assert_eq!({ actual.y }, (-2.75f32 * scale).round() / scale);
    assert_eq!(env.mem.read(output), 0xa1b2c3d4u32);
    assert_eq!(env.mem.read(output + 3), 0xa1b2c3d4u32);
    env.mem.free(output.cast());
    release(env, view);
    release(env, pool);
    env.cpu.regs_mut().copy_from_slice(&saved);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-FRAMEWORK-RESOURCES] iOS27 loaded-image identifier discovery, non-exported class ownership, two same-name localization tables, scalar pixel exports and ARM32 point sret/guards passed; original Music visuals require separate review");
}
