//! Native iOS27 UIImage API checks. Synthetic resources never enter a game run.
use crate::{
    frameworks::{
        core_graphics::{cg_image::CGImageRef, CGPoint, CGRect, CGSize},
        foundation::ns_string,
    },
    objc::{id, msg, msg_class, nil, release},
    Environment,
};

pub fn run(env: &mut Environment) {
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let missing = ns_string::get_static_str(env, "ci-absent-image.png");
    let absent: id = msg_class![env; UIImage imageNamed:missing];
    assert!(
        absent == nil,
        "missing images must not become 1x1 placeholders"
    );
    let invalid = ns_string::get_static_str(env, "ci-image-invalid.png");
    let invalid: id = msg_class![env; UIImage imageNamed:invalid];
    assert!(invalid == nil);
    let name = ns_string::get_static_str(env, "ci-image-0");
    let image: id = msg_class![env; UIImage imageNamed:name];
    assert!(image != nil);
    let scale: f32 = msg![env; image scale];
    let size: CGSize = msg![env; image size];
    assert_eq!(scale, 2.0);
    assert_eq!((size.width, size.height), (3.0, 2.0));
    let same: id = msg_class![env; UIImage imageNamed:name];
    assert!(same == image);
    let cg: CGImageRef = msg![env; image CGImage];
    let rotated: id =
        msg_class![env; UIImage imageWithCGImage:cg scale:(2.0f32) orientation:(2i32)];
    let size: CGSize = msg![env; rotated size];
    assert_eq!((size.width, size.height), (2.0, 3.0));
    let stretch: id = msg![env; image stretchableImageWithLeftCapWidth:(1i32) topCapHeight:(1i32)];
    let scale: f32 = msg![env; stretch scale];
    assert_eq!(scale, 2.0);
    let bundle: id = msg_class![env; NSBundle mainBundle];
    let scoped: id =
        msg_class![env;UIImage imageNamed:name inBundle:bundle compatibleWithTraitCollection:nil];
    assert_eq!(scoped, image);
    let legacy_scoped:id=msg_class![env;UIImage imageNamed:name inBundle:bundle];assert_eq!(legacy_scoped,image);
    let base: id = msg![env;bundle bundlePath];
    let nested_name = ns_string::get_static_str(env, "ci-images.bundle");
    let nested_path: id = msg![env;base stringByAppendingPathComponent:nested_name];
    let nested: id = msg_class![env;NSBundle bundleWithPath:nested_path];
    assert_ne!(nested, nil);
    let scoped: id =
        msg_class![env;UIImage imageNamed:name inBundle:nested compatibleWithTraitCollection:nil];
    assert_ne!(scoped, nil);
    assert_ne!(scoped, image);
    let size: CGSize = msg![env;scoped size];
    assert_eq!((size.width, size.height), (6.0, 4.0));
    let explicit = ns_string::get_static_str(env, "ci-image-0@2x~iphone.png");
    let catalog_name = ns_string::get_static_str(env, "ci-catalog.bundle");
    let catalog_path: id = msg![env;base stringByAppendingPathComponent:catalog_name];
    let catalog: id = msg_class![env;NSBundle bundleWithPath:catalog_path];
    let catalog_asset = ns_string::get_static_str(env, "catalog-only");
    let traits: id = msg_class![env;UITraitCollection traitCollectionWithDisplayScale:2.0f32];
    let asset: id = msg_class![env;UIImage imageNamed:catalog_asset inBundle:catalog compatibleWithTraitCollection:traits];
    assert_ne!(
        asset, nil,
        "native-compiled catalog must be decoded by modern UIKit"
    );
    let asset_size: CGSize = msg![env;asset size];
    assert_eq!((asset_size.width, asset_size.height), (3.0, 2.0));
    let asset_scale: f32 = msg![env;asset scale];
    assert_eq!(asset_scale, 2.0);
    let repeated: id = msg_class![env;UIImage imageNamed:catalog_asset inBundle:catalog compatibleWithTraitCollection:traits];
    assert_eq!(asset, repeated);
    let absent: id = msg_class![env;UIImage imageNamed:catalog_asset inBundle:nested compatibleWithTraitCollection:traits];
    assert_eq!(absent, nil, "catalog lookup must not search another bundle");
    let path: id = msg![env; bundle pathForResource:explicit ofType:nil];
    let direct: id = msg_class![env; UIImage imageWithContentsOfFile:path];
    let size: CGSize = msg![env; direct size];
    assert_eq!((size.width, size.height), (3.0, 2.0));
    let bad: id = msg_class![env; UIImage imageWithData:nil];
    assert!(bad == nil);
    for index in 1..14 {
        let name = ns_string::from_rust_string(env, format!("ci-image-{index}.png"));
        let found: id = msg_class![env; UIImage imageNamed:name];
        assert!(found != nil);
        release(env, name);
    }
    // Eviction must not invalidate earlier autoreleased returns.
    let size: CGSize = msg![env; image size];
    assert_eq!((size.width, size.height), (3.0, 2.0));
    let button: id = msg_class![env; UIButton buttonWithType:(0i32)];
    () = msg![env; button setBackgroundImage:image forState:(0u32)];
    () = msg![env; button sizeToFit];
    let frame: CGRect = msg![env; button frame];
    assert_eq!((frame.size.width, frame.size.height), (3.0, 2.0));
    let title = ns_string::get_static_str(env, "Confirm");
    () = msg![env; button setTitle:title forState:(0u32)];
    let fitted: CGSize = msg![env; button sizeThatFits:(CGSize { width:1000.0,height:1000.0 })];
    assert!(fitted.width > 3.0 && fitted.height > 2.0);
    // Repeated title-only layout must not turn a previous CGRect/CGSize stack
    // result into a phantom foreground image or clip the label to a few pixels.
    for text in ["Day", "Month", "Year", "2026", "Confirm"] {
        let title = ns_string::get_static_str(env, text);
        () = msg![env;button setTitle:title forState:0u32];
        let bounds = CGRect {
            origin: CGPoint { x: 0.0, y: 0.0 },
            size: CGSize {
                width: 80.0,
                height: 24.0,
            },
        };
        let label: id = msg![env;button titleLabel];
        let font: id = msg![env;label font];
        let natural: CGSize = msg![env;title sizeWithFont:font];
        for _ in 0..4 {
            let image_rect: CGRect = msg![env;button imageRectForContentRect:bounds];
            let title_rect: CGRect = msg![env;button titleRectForContentRect:bounds];
            assert_eq!({ image_rect.size.width }, 0.0);
            assert_eq!({ image_rect.size.height }, 0.0);
            assert_eq!({ title_rect.size.width }, natural.width.min(80.0));
        }
    }
    () = msg![env; button setImage:image forState:(0u32)];
    let button_frame = CGRect {
        origin: CGPoint::default(),
        size: CGSize {
            width: 323.0,
            height: 40.0,
        },
    };
    () = msg![env;button setFrame:button_frame];
    let view: id = msg![env;button imageView];
    let measured: CGSize = msg![env;view sizeThatFits:(CGSize{width:999.0,height:999.0})];
    assert_eq!(
        measured, size,
        "UIImageView sizing follows image point size"
    );
    let current: CGRect = msg![env;view bounds];
    assert_eq!(
        current.size, size,
        "imageView query must expose current control layout"
    );
    let bounds = CGRect {
        origin: CGPoint { x: 10.0, y: 20.0 },
        size: CGSize {
            width: 200.0,
            height: 80.0,
        },
    };
    let image_rect: CGRect = msg![env; button imageRectForContentRect:bounds];
    let title_rect: CGRect = msg![env; button titleRectForContentRect:bounds];
    assert_eq!((image_rect.size.width, image_rect.size.height), (3.0, 2.0));
    assert!(
        title_rect.size.width > 0.0
            && title_rect.origin.x >= image_rect.origin.x + image_rect.size.width
    );
    // Insets use the guest's four-float UIEdgeInsets ABI, represented here
    // by CGRect with the same four-word layout.
    let edge = CGRect {
        origin: CGPoint { x: 1.0, y: 2.0 },
        size: CGSize {
            width: 3.0,
            height: 4.0,
        },
    };
    () = msg![env; button setContentEdgeInsets:edge];
    let content: CGRect = msg![env; button contentRectForBounds:bounds];
    assert_eq!(
        (
            content.origin.x,
            content.origin.y,
            content.size.width,
            content.size.height
        ),
        (12.0, 21.0, 194.0, 76.0)
    );
    () = msg![env; button setSelected:true];
    let selected: id = msg![env; button currentImage];
    assert!(selected == image);
    eprintln!("[CI-BUTTON-TEST] native iOS27 natural image/title size, sizeToFit, nonoverlapping content rectangles, insets and state fallback passed");
    release(env, pool);
    eprintln!("[CI-IMAGE-TEST] native iOS27 suffix lookup, scale, point sizes, orientation metadata, cap scale, nil failures and cache lifetime passed");
}
