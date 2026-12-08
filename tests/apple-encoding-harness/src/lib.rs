#![cfg(target_vendor = "apple")]
#[path = "../../../runtime/src/frameworks/core_foundation/cf_string/oldnewios_encoding/native.rs"]
mod native;

#[test]
fn sizing_covers_multilingual_text_and_guest_index_overflow() {
    let value = "Latin 汉字 🙂";
    let units = value.encode_utf16().count() as i32;
    assert!(native::maximum_size(units, 0x0800_0100) as usize >= value.len());
    assert!(native::maximum_size(units, 0x100) >= units * 2);
    assert_eq!(native::maximum_size(-1, 0x0800_0100), -1);
    assert_eq!(native::maximum_size(i32::MAX, 0x0800_0100), -1);
    // CoreFoundation may conservatively return length for an unknown charset;
    // name/availability queries, not this size bound, validate identifiers.
}

#[test]
fn iana_aliases_and_invalid_identifiers_use_the_system_tables() {
    for encoding in [0x0800_0100, 0x0201, 0x0500, 0x0a01, 0x100] {
        if let Some(name) = native::iana_name(encoding) {
            assert_eq!(native::from_iana_name(&name), encoding, "{name}");
        }
    }
    assert_eq!(native::from_iana_name("uTf-8"), 0x0800_0100);
    assert_eq!(native::from_iana_name("not-a-real-charset"), u32::MAX);
    assert!(native::iana_name(u32::MAX).is_none());
}

#[test]
fn windows_codepages_roundtrip_beyond_western_latin() {
    for codepage in [1251, 1252, 932, 936, 949, 950, 65001] {
        let encoding = native::from_windows_codepage(codepage);
        assert_ne!(encoding, u32::MAX);
        assert_eq!(native::windows_codepage(encoding), codepage);
    }
}
