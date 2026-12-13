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
        let weighted: unsafe extern "C" fn(*mut c_void,*mut c_void,f64,f64)->*mut c_void=std::mem::transmute(objc_msgSend as *const ());
        for weight in [-0.8,-0.6,-0.4,0.0,0.23,0.3,0.4,0.56,0.62] {
            for name in [c"systemFontOfSize:weight:",c"monospacedDigitSystemFontOfSize:weight:"] {
                let font=weighted(font_class,sel_registerName(name.as_ptr()),20.0,weight);
                assert!(!font.is_null());assert_eq!(number(font,sel_registerName(c"pointSize".as_ptr())),20.0);
            }
        }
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
    use crate::abi::CallFromHost;
    let lookup=env.dyld.create_proc_address(&mut env.mem,&mut env.cpu,"_dlsym").unwrap();
    let global=crate::mem::MutVoidPtr::from_bits((-2i32) as u32);
    for (name,expected) in [("UIFontWeightUltraLight",-0.8f32),("UIFontWeightThin",-0.6),("UIFontWeightLight",-0.4),("UIFontWeightRegular",0.0),("UIFontWeightMedium",0.23),("UIFontWeightSemibold",0.3),("UIFontWeightBold",0.4),("UIFontWeightHeavy",0.56),("UIFontWeightBlack",0.62)] {
        let symbol=env.mem.alloc_and_write_cstr(name.as_bytes());let address:crate::mem::MutVoidPtr=lookup.call_from_host(env,(global,symbol.cast_const()));
        assert!(!address.is_null());let value:f32=env.mem.read(address.cast());assert_eq!(value,expected);env.mem.free(symbol.cast());
    }
    for (name,expected) in [("UIFontDescriptorOpticalSizeAttribute","NSCTFontOpticalSizeAttribute"),("UIFontDescriptorPostScriptNameAttribute","NSCTFontPostScriptNameAttribute"),("UIFontDescriptorVariationAttribute","NSCTFontVariationAttribute"),("UIFontFeatureTypeIdentifierKey","CTFeatureTypeIdentifier"),("UIFontFeatureSelectorIdentifierKey","CTFeatureSelectorIdentifier"),("UIFontWidthTrait","NSCTFontProportionTrait")] {
        let symbol=env.mem.alloc_and_write_cstr(name.as_bytes());let address:crate::mem::MutVoidPtr=lookup.call_from_host(env,(global,symbol.cast_const()));
        assert!(!address.is_null());let value:id=env.mem.read(address.cast());assert_eq!(crate::frameworks::foundation::ns_string::to_rust_string(env,value),expected);env.mem.free(symbol.cast());
    }
    let trait_key=get_static_str(env,"NSCTFontTraitsAttribute");let weight_key=get_static_str(env,"NSCTFontWeightTrait");
    let feature_key=get_static_str(env,"NSCTFontFeatureSettingsAttribute");
    for weight in [-0.8f32,-0.6,-0.4,0.0,0.23,0.3,0.4,0.56,0.62] {
        let font:id=msg_class![env;UIFont systemFontOfSize:20.0f32 weight:weight];assert_ne!(font,nil);
        let height:f32=msg![env;font lineHeight];assert!(height>0.0);
        let resized:id=msg![env;font fontWithSize:24.0f32];
        let descriptor:id=msg![env;resized fontDescriptor];let attributes:id=msg![env;descriptor fontAttributes];
        let traits:id=msg![env;attributes objectForKey:trait_key];let value:id=msg![env;traits objectForKey:weight_key];
        let actual:f32=msg![env;value floatValue];assert_eq!(actual,weight);
        let digits:id=msg_class![env;UIFont monospacedDigitSystemFontOfSize:20.0f32 weight:weight];
        let descriptor:id=msg![env;digits fontDescriptor];let attributes:id=msg![env;descriptor fontAttributes];
        let features:id=msg![env;attributes objectForKey:feature_key];let count:u32=msg![env;features count];assert_eq!(count,1);
    }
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
    let ordinary: id = msg_class![env;UIFont systemFontOfSize:19.0f32];
    verify_text_measurement(env, ordinary);
    let style = get_static_str(env, "UICTFontTextStyleBody");
    let standard: id = msg_class![env;UIFont preferredFontForTextStyle:style];
    let styled_desc: id =
        msg_class![env;UIFontDescriptor preferredFontDescriptorWithTextStyle:style];
    let styled: id = msg_class![env;UIFont fontWithDescriptor:styled_desc size:0.0f32];
    for value in [-20.0f32, 0.0, 11.5, 70.0] {
        for font in [ordinary, standard, styled] {
            let actual: f32 = msg![env;font _scaledValueForValue:value];
            assert!(
                (actual - value).abs() < 0.001,
                "standard font scaling must not erase dimensions"
            );
        }
    }
    let view: id = msg_class![env;_UIBackdropView alloc];
    let view: id = msg![env;view initWithPrivateStyle:2020i32];
    let frame = crate::frameworks::core_graphics::CGRect {
        origin: Default::default(),
        size: crate::frameworks::core_graphics::CGSize {
            width: 213.0,
            height: 127.0,
        },
    };
    () = msg![env;view setFrame:frame];
    () = msg![env;view layoutIfNeeded];
    let content: id = msg![env;view contentView];
    assert_ne!(content, nil);
    let again: id = msg![env;view contentView];
    assert_eq!(content, again);
    let bounds: crate::frameworks::core_graphics::CGRect = msg![env;content bounds];
    assert_eq!(bounds.size, frame.size);
    let child: id = msg_class![env;UILabel new];
    () = msg![env;content addSubview:child];
    let attached: bool = msg![env;child isDescendantOfView:view];
    assert!(attached);
    let attached: bool = msg![env;view isDescendantOfView:child];
    assert!(!attached);
    let traits: id = msg![env;view traitCollection];
    assert_ne!(traits, nil);
    let device: id = msg_class![env;UIDevice currentDevice];
    let idiom: i32 = msg![env;device userInterfaceIdiom];
    let actual: i32 = msg![env;traits userInterfaceIdiom];
    assert_eq!(actual, idiom);
    let horizontal: i32 = msg![env;traits horizontalSizeClass];
    assert_eq!(horizontal, if idiom == 1 { 2 } else { 1 });
    let compact: id = msg_class![env;UITraitCollection traitCollectionWithHorizontalSizeClass:1i32];
    let regular: id = msg_class![env;UITraitCollection traitCollectionWithVerticalSizeClass:2i32];
    let array: id = msg_class![env;NSMutableArray array];
    () = msg![env;array addObject:compact];
    () = msg![env;array addObject:regular];
    let merged: id =
        msg_class![env;UITraitCollection traitCollectionWithTraitsFromCollections:array];
    let has: bool = msg![env;merged containsTraitsInCollection:compact];
    assert!(has);
    let actual: i32 = msg![env;merged verticalSizeClass];
    assert_eq!(actual, 2);
    release(env, child);
    release(env, view);
    release(env, pool);
    eprintln!("[CI-TRAIT-BACKDROP] guest size/idiom traits, trait composition, backdrop content ownership/resizing, descendant queries and unchanged standard font scaling passed; blur rendering not certified");
    eprintln!("[CI-FONT-DESCRIPTOR] native UIKit oracle and guest immutable attributes, symbolic traits, zero/explicit sizing, descriptor preservation on resize passed; exact system font glyph equivalence not certified");
}

fn verify_text_measurement(env: &mut Environment, font: id) {
    use crate::frameworks::core_graphics::{CGRect, CGSize};
    let shadow: id = msg_class![env;NSShadow new];
    let color: id = msg_class![env;UIColor blackColor];
    let offset = CGSize {
        width: -1.0,
        height: 2.0,
    };
    () = msg![env;shadow setShadowColor:color];
    () = msg![env;shadow setShadowOffset:offset];
    () = msg![env;shadow setShadowBlurRadius:3.5f32];
    let copy: id = msg![env;shadow copy];
    release(env, shadow);
    let saved: id = msg![env;copy shadowColor];
    let size: CGSize = msg![env;copy shadowOffset];
    let blur: f32 = msg![env;copy shadowBlurRadius];
    assert_eq!((saved, size, blur), (color, offset, 3.5));
    release(env, copy);
    let ctx: id = msg_class![env;NSStringDrawingContext new];
    let key = get_static_str(env, "NSFont");
    let attrs: id = msg_class![env;NSDictionary dictionaryWithObject:font forKey:key];
    let text = get_static_str(env, "A line of text for measurement");
    let limit = CGSize {
        width: 350.0,
        height: 80.0,
    };
    () = msg![env;ctx setMinimumScaleFactor:0.6f32];
    let bounds: CGRect =
        msg![env;text boundingRectWithSize:limit options:1u32 attributes:attrs context:ctx];
    let scale: f32 = msg![env;ctx actualScaleFactor];
    let total: CGRect = msg![env;ctx totalBounds];
    assert!(bounds.size.width > 0.0 && bounds.size.height > 0.0);
    assert!(total.size.width > 0.0 && total.size.height > 0.0);
    assert!((0.6..=1.0).contains(&scale));
    use crate::abi::CallFromHost;
    use crate::frameworks::{core_graphics::cg_bitmap_context, uikit::ui_graphics};
    let sample = get_static_str(env, "First line\nSecond line\nThird line");
    let part: id = msg_class![env;NSAttributedString alloc];
    let part: id = msg![env;part initWithString:sample attributes:attrs];
    let value: id = msg_class![env;NSMutableAttributedString new];
    () = msg![env;value appendAttributedString:part];
    release(env, part);
    let composed: id = msg![env;value string];
    let same: bool = msg![env;composed isEqualToString:sample];
    assert!(same);
    let unbounded = CGSize {
        width: 200.0,
        height: f32::MAX,
    };
    let all: CGRect = msg![env;value boundingRectWithSize:unbounded options:33u32 context:nil];
    () = msg![env;ctx setMaximumNumberOfLines:1u32];
    () = msg![env;ctx setWantsBaselineOffset:true];
    () = msg![env;ctx setWrapsForTruncationMode:true];
    () = msg![env;ctx setCachesLayout:true];
    let one: CGRect = msg![env;value boundingRectWithSize:unbounded options:33u32 context:ctx];
    let baseline: f32 = msg![env;ctx baselineOffset];
    let first_baseline:f32=msg![env;ctx firstBaselineOffset];assert_eq!(first_baseline,baseline);
    assert!(one.size.width > 0.0 && one.size.height > 0.0 && one.size.height < all.size.height);
    assert!(baseline > 0.0);
    let begin = env
        .dyld
        .create_proc_address(
            &mut env.mem,
            &mut env.cpu,
            "_UIGraphicsBeginImageContextWithOptions",
        )
        .unwrap();
    let end = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_UIGraphicsEndImageContext")
        .unwrap();
    let rect = CGRect {
        origin: Default::default(),
        size: CGSize {
            width: 200.0,
            height: 100.0,
        },
    };
    let _: () = begin.call_from_host(env, (rect.size, false, 2.0f32));
    let center = env.dyld.create_proc_address(&mut env.mem, &mut env.cpu, "_UIRectCenteredIntegralRectScale").unwrap();
    let inner = CGRect { origin: Default::default(), size: CGSize { width: 101.0, height: 21.0 } };
    let destination = env.mem.alloc(crate::mem::guest_size_of::<CGRect>()).cast::<CGRect>();
    let _: () = center.call_from_host(env, (destination, inner, rect, 2.0f32));
    let centered: CGRect = env.mem.read(destination);
    env.mem.free(destination.cast());
    assert_eq!({centered.size}, {inner.size});
    assert_eq!(({centered.origin.x}, {centered.origin.y}), (49.5, 39.5));
    use crate::frameworks::core_foundation::cf_type;
    let date: id = msg_class![env;NSDate date];
    assert_eq!(cf_type::CFGetTypeID(env, date), cf_type::CFDateGetTypeID(env));
    assert_eq!(cf_type::CFGetTypeID(env, composed), cf_type::CFStringGetTypeID(env));
    () = msg![env;value drawWithRect:rect options:33u32 context:ctx];
    let bitmap = ui_graphics::UIGraphicsGetCurrentContext(env);
    let (width, height, data) = cg_bitmap_context::get_data(&env.objc, bitmap);
    let pixels = env.mem.bytes_at(data.cast(), width * height * 4);
    let (top, bottom) = pixels.split_at(pixels.len() / 2);
    assert!(top.chunks_exact(4).any(|p| p[3] > 0), "missing first line");
    assert!(
        bottom.chunks_exact(4).all(|p| p[3] == 0),
        "unexpected lower line or inverted bitmap"
    );
    let _: () = end.call_from_host(env, ());
    release(env, value);
    release(env, ctx);
    eprintln!("[CI-TEXT-MEASUREMENT] native text bounds, drawing context and shadow copy passed");
}
