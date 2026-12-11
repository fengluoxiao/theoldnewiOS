// Native API evidence only. Synthetic metadata cannot certify the Music UI.
pub(crate) fn ci_verify_framework_classes(env: &mut crate::Environment) {
    use crate::dyld::Dyld;
    use crate::mach_o::{MachO, Section, SectionType};
    fn words(mem: &mut Mem, values: &[u32]) -> crate::mem::MutPtr<u32> {
        let out = mem.alloc((values.len() * 4) as u32).cast::<u32>();
        for (index, &value) in values.iter().enumerate() {
            mem.write(out + index as u32, value);
        }
        out
    }
    fn image(
        mem: &mut Mem,
        name: &str,
        start: u32,
        size: u32,
        align: u32,
    ) -> (MachO, Class, Class, crate::mem::MutPtr<u32>) {
        let name_ptr = mem.alloc_and_write_cstr(name.as_bytes());
        let offset = words(mem, &[start]);
        let field_name = mem.alloc_and_write_cstr(b"field");
        let encoding = mem.alloc_and_write_cstr(b"Q");
        let ivars = words(
            mem,
            &[
                20,
                1,
                offset.to_bits(),
                field_name.to_bits(),
                encoding.to_bits(),
                align,
                8,
            ],
        );
        let first_method = mem.alloc_and_write_cstr(b"bridgeFirst");
        let second_method = mem.alloc_and_write_cstr(b"bridgeSecond");
        let signature = mem.alloc_and_write_cstr(b"v8@0:4");
        let methods = words(
            mem,
            &[
                15,
                2,
                first_method.to_bits(),
                signature.to_bits(),
                0,
                second_method.to_bits(),
                signature.to_bits(),
                0,
            ],
        );
        let ro = words(
            mem,
            &[
                0,
                start,
                size,
                0,
                name_ptr.to_bits(),
                methods.to_bits(),
                0,
                ivars.to_bits(),
                0,
                0,
            ],
        );
        let meta_ro = words(mem, &[1, 4, 20, 0, name_ptr.to_bits(), 0, 0, 0, 0, 0]);
        let meta = words(mem, &[0, 0, 0, 0, meta_ro.to_bits()]);
        let class = words(mem, &[meta.to_bits(), 0, 0, 0, ro.to_bits()]);
        let list = words(mem, &[class.to_bits()]);
        let bin = MachO {
            name: name.into(),
            dynamic_libraries: vec![],
            sections: vec![Section {
                name: "__objc_classlist".into(),
                addr: list.to_bits(),
                size: 4,
                type_: SectionType::Normal,
                dyld_indirect_symbol_info: None,
            }],
            exported_symbols: Default::default(),
            dynamic_exports: Default::default(),
            external_relocations: vec![],
            entry_point_pc: None,
            entry_point_is_lc_main: false,
            last_segment_end: 0,
            text_base: 0,
        };
        (bin, class.cast(), meta.cast(), offset)
    }
    let mut mem = Mem::new();
    mem.set_null_segment_size(4096);
    let mut objc = ObjC::new();
    let mut dyld = Dyld::new();
    let (mut base, base_class, base_meta, base_offset) = image(&mut mem, "BridgeBase", 4, 32, 2);
    let (mut child, child_class, child_meta, child_offset) =
        image(&mut mem, "BridgeChild", 4, 12, 3);
    let (mut grand, grand_class, grand_meta, grand_offset) =
        image(&mut mem, "BridgeGrandchild", 12, 20, u32::MAX);
    for (bin, class, meta, parent) in [
        (&mut grand, grand_class, grand_meta, "BridgeChild"),
        (&mut child, child_class, child_meta, "BridgeBase"),
        (&mut base, base_class, base_meta, "NSObject"),
    ] {
        bin.external_relocations
            .push((class.to_bits() + 4, format!("_OBJC_CLASS_$_{parent}")));
        bin.external_relocations
            .push((meta.to_bits() + 4, format!("_OBJC_METACLASS_$_{parent}")));
        bin.external_relocations
            .push((meta.to_bits(), "_OBJC_METACLASS_$_NSObject".into()));
    }
    let bins = [grand, child, base]; // Deliberately reverse inheritance order.
    dyld.do_initial_linking(&env.bundle, &bins, &mut mem, &mut objc);
    assert_eq!(objc.get_known_class("BridgeBase", &mut mem), base_class);
    assert_eq!(
        objc.borrow::<ClassHostObject>(child_class).superclass,
        base_class
    );
    assert_eq!(
        objc.borrow::<ClassHostObject>(grand_class).superclass,
        child_class
    );
    assert_eq!(mem.read(base_offset), 4);
    assert_eq!(
        mem.read(child_offset),
        36,
        "align exponent must round the layout growth to eight bytes"
    );
    assert_eq!(
        mem.read(grand_offset),
        44,
        "reconciliation must propagate across images"
    );
    assert_eq!(
        objc.borrow::<ClassHostObject>(child_class).ivars["field"]
            .0
            .to_bits(),
        child_offset.to_bits(),
        "ivar offset cell identity must remain stable"
    );
    assert_eq!(
        objc.borrow::<ClassHostObject>(grand_class).instance_size,
        52
    );
    let second = objc.lookup_selector("bridgeSecond").unwrap();
    assert!(
        objc.class_has_uninherited_method(base_class, second),
        "preoptimized method-list flags must not change the stride"
    );
    // A second reconciliation must not shift ivars again.
    objc.reconcile_image_classes(&mut mem);
    assert_eq!(mem.read(child_offset), 36);
    assert_eq!(mem.read(grand_offset), 44);
    eprintln!("[CI-FRAMEWORK-CLASSES-TEST] native iOS27 multi-image class predeclaration, cross-image import identity, reversed inheritance, ivar offset-cell contents, alignment and idempotence passed; original Music UI not certified");
}
