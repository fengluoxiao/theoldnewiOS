//! Descriptor immutability, nested traits and font size resolution on iOS 27.
use crate::{
    frameworks::foundation::ns_string::get_static_str,
    objc::{id, msg, msg_class, nil, release},
    Environment,
};
use std::ffi::{c_char, c_void};
#[link(name = "objc")]
extern "C" {
    fn objc_getClass(name: *const c_char) -> *mut c_void;
    fn sel_registerName(name: *const c_char) -> *mut c_void;
    fn objc_msgSend();
}
pub(crate) fn run(env: &mut Environment) {
    // Native UIKit is the contract oracle; avoid assuming a particular current
    // system font name or Dynamic Type size on the modern host.
    unsafe {
        let object: unsafe extern "C" fn(*mut c_void, *mut c_void) -> *mut c_void =
            std::mem::transmute(objc_msgSend as *const ());
        let sized: unsafe extern "C" fn(*mut c_void, *mut c_void, f64) -> *mut c_void =
            std::mem::transmute(objc_msgSend as *const ());
        let number: unsafe extern "C" fn(*mut c_void, *mut c_void) -> f64 =
            std::mem::transmute(objc_msgSend as *const ());
        let traits: unsafe extern "C" fn(*mut c_void, *mut c_void, u32) -> *mut c_void =
            std::mem::transmute(objc_msgSend as *const ());
        let get_traits: unsafe extern "C" fn(*mut c_void, *mut c_void) -> u32 =
            std::mem::transmute(objc_msgSend as *const ());
        let make: unsafe extern "C" fn(*mut c_void, *mut c_void, *mut c_void, f64) -> *mut c_void =
            std::mem::transmute(objc_msgSend as *const ());
        let font_class = objc_getClass(c"UIFont".as_ptr());
        let base = sized(
            font_class,
            sel_registerName(c"systemFontOfSize:".as_ptr()),
            19.0,
        );
        let desc = object(base, sel_registerName(c"fontDescriptor".as_ptr()));
        let changed = traits(
            desc,
            sel_registerName(c"fontDescriptorWithSymbolicTraits:".as_ptr()),
            3,
        );
        assert!(!changed.is_null());
        assert_eq!(
            get_traits(changed, sel_registerName(c"symbolicTraits".as_ptr())) & 3,
            3
        );
        assert_eq!(number(desc, sel_registerName(c"pointSize".as_ptr())), 19.0);
        for (requested, expected) in [(0.0, 19.0), (31.0, 31.0)] {
            let font = make(
                font_class,
                sel_registerName(c"fontWithDescriptor:size:".as_ptr()),
                changed,
                requested,
            );
            assert!(!font.is_null());
            assert_eq!(
                number(font, sel_registerName(c"pointSize".as_ptr())),
                expected
            );
        }
    }
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let name = get_static_str(env, "Helvetica");
    let attrs: id = msg_class![env;NSMutableDictionary dictionary];
    let name_key = get_static_str(env, "NSFontNameAttribute");
    let size_key = get_static_str(env, "NSFontSizeAttribute");
    let feature_key = get_static_str(env, "test-preserved-attribute");
    () = msg![env;attrs setObject:name forKey:name_key];
    let size: id = msg_class![env;NSNumber numberWithFloat:19.0f32];
    () = msg![env;attrs setObject:size forKey:size_key];
    () = msg![env;attrs setObject:name forKey:feature_key];
    let desc: id = msg_class![env;UIFontDescriptor fontDescriptorWithFontAttributes:attrs];
    () = msg![env;attrs removeAllObjects];
    let original: f32 = msg![env;desc pointSize];
    assert_eq!(original, 19.0);
    let changed: id = msg![env;desc fontDescriptorWithSymbolicTraits:3u32];
    let original_traits: u32 = msg![env;desc symbolicTraits];
    assert_eq!(original_traits, 0);
    let changed_traits: u32 = msg![env;changed symbolicTraits];
    assert_eq!(changed_traits, 3);
    for (requested, expected) in [(0.0f32, 19.0f32), (31.0, 31.0)] {
        let font: id = msg_class![env;UIFont fontWithDescriptor:changed size:requested];
        assert_ne!(font, nil);
        let actual: f32 = msg![env;font pointSize];
        assert_eq!(actual, expected);
        let roundtrip: id = msg![env;font fontDescriptor];
        let actual_traits: u32 = msg![env;roundtrip symbolicTraits];
        assert_eq!(actual_traits, 3);
        let value: id = msg![env;roundtrip objectForKey:feature_key];
        assert_eq!(value, name);
        let resized: id = msg![env;font fontWithSize:23.0f32];
        let resized_desc: id = msg![env;resized fontDescriptor];
        let value: id = msg![env;resized_desc objectForKey:feature_key];
        assert_eq!(value, name);
        let actual: f32 = msg![env;resized pointSize];
        assert_eq!(actual, 23.0);
    }
    let other: id = msg_class![env;NSObject new];
    let equal: bool = msg![env;desc isEqual:other];
    assert!(!equal);
    release(env, other);
    release(env, pool);
    eprintln!("[CI-FONT-DESCRIPTOR] native UIKit oracle and guest immutable attributes, symbolic traits, zero/explicit sizing, descriptor preservation on resize passed; exact system font glyph equivalence not certified");
}
