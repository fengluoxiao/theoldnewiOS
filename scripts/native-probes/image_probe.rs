//! Native iOS27 UIImage API checks. Synthetic resources never enter a game run.
use crate::{
    frameworks::{
        core_graphics::{cg_image::CGImageRef, CGSize},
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
    let explicit = ns_string::get_static_str(env, "ci-image-0@2x~iphone.png");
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
    release(env, pool);
    eprintln!("[CI-IMAGE-TEST] native iOS27 suffix lookup, scale, point sizes, orientation metadata, cap scale, nil failures and cache lifetime passed");
}
