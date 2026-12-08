#[path = "../../../runtime/src/objc/oldnewios_signature/encoding.rs"]
pub mod encoding;

#[cfg(test)]
mod tests {
    use super::encoding::*;
    #[test]
    fn initializer_frame_has_real_object_return_and_all_four_rect_words() {
        let types = method_types("@24@0:4{CGRect={CGPoint=ff}{CGSize=ff}}8").unwrap();
        assert_eq!(types.len(), 4);
        assert_eq!(types[0].kind, Kind::Object);
        assert_eq!(types[0].size, 4);
        assert_eq!(
            (types[3].size, types[3].align, types[3].words()),
            (16, 4, 4)
        );
        let values = [1.25f32, -4.5, 320.0, 480.0];
        let bytes: Vec<_> = values.into_iter().flat_map(f32::to_le_bytes).collect();
        assert_eq!(types[3].argument_words(&bytes), values.map(f32::to_bits));
        assert_eq!(frame_length(&types[1..]), 24);
    }
    #[test]
    fn double_integer_and_aggregate_returns_select_distinct_abi_paths() {
        for (code, size) in [("d", 8), ("q", 8), ("Q", 8), ("f", 4), ("s", 2), ("c", 1)] {
            let t = method_types(&format!("{code}@:")).unwrap().remove(0);
            assert_eq!(t.size, size);
            assert!(!t.stret());
        }
        assert!(method_types("{CGRect={CGPoint=ff}{CGSize=ff}}@:").unwrap()[0].stret());
        assert!(!method_types("{Tiny=cc}@:").unwrap()[0].stret());
    }
    #[test]
    fn quoted_fields_objects_blocks_arrays_unions_and_pointer_qualifiers_are_atomic_types() {
        let types =
            method_types("v40@0:4@\"NSString\"8@?12r^{Pair=iq}16[3S]20(Choice=dc)28").unwrap();
        assert_eq!(types.len(), 8);
        assert_eq!(types[3].encoding, "@\"NSString\"");
        assert_eq!(types[4].kind, Kind::Block);
        assert_eq!(types[5].size, 4);
        assert_eq!(types[6].size, 6);
        assert_eq!((types[7].size, types[7].align), (8, 4));
        let nested = method_types("{Pair=\"tag\"c\"value\"d}@:").unwrap();
        assert_eq!((nested[0].size, nested[0].align), (12, 4));
    }
    #[test]
    fn signed_narrow_arguments_extend_without_overreading_buffers() {
        for (code, bytes, expected) in [
            ("c", vec![0x80], 0xffffff80),
            ("C", vec![0x80], 0x80),
            ("s", vec![0x00, 0x80], 0xffff8000),
            ("S", vec![0x00, 0x80], 0x8000),
        ] {
            let types = method_types(&format!("v@:{code}")).unwrap();
            assert_eq!(types[3].argument_words(&bytes), [expected]);
        }
    }
    #[test]
    fn guest_offsets_and_host_rust_shapes_do_not_depend_on_host_pointer_size() {
        assert_eq!(method_types("v16@0:4i-8^v+12").unwrap().len(), 5);
        for (rust, objc) in [
            ("touchHLE::mem::Ptr<u8, false>", "^C"),
            (
                "touchHLE::mem::Ptr<touchHLE::objc::objects::objc_object, true>",
                "@",
            ),
            (
                "touchHLE::frameworks::core_graphics::CGRect",
                "{CGRect={CGPoint=ff}{CGSize=ff}}",
            ),
            ("usize", "I"),
            ("touchHLE::mem::Ptr<core::ffi::c_void>", "^v"),
        ] {
            assert_eq!(rust_type(rust).as_deref(), Some(objc));
        }
        assert_eq!(rust_type("UnknownByValueStruct"), None);
    }
    #[test]
    fn malformed_and_unsupported_encodings_do_not_become_void_signatures() {
        for code in [
            "",
            "v",
            "v@",
            "v@:{Broken",
            "v@:[2i",
            "v@:@\"bad",
            "v@:b3",
            "v@:[4294967296i]",
        ] {
            assert!(method_types(code).is_err(), "{code}");
        }
        let nested = format!("v@:{}i", "^".repeat(66));
        assert!(method_types(&nested).is_err());
    }
}
