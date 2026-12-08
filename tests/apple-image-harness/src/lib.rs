#![cfg(target_vendor = "apple")]
#[path = "../../../runtime/src/image/native_apple.rs"]
mod native_apple;

#[test]
fn png_keeps_row_order_rgba_channels_and_premultiplied_alpha() {
    let (pixels, dimensions) =
        native_apple::decode(include_bytes!("../fixtures/colors.png")).unwrap();
    assert_eq!(dimensions, (2, 2));
    assert_eq!(
        pixels,
        [255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 128, 128, 0, 0, 0, 0]
    );
}

#[test]
fn jpeg_is_opaque_and_keeps_color() {
    let (pixels, dimensions) =
        native_apple::decode(include_bytes!("../fixtures/solid.jpg")).unwrap();
    assert_eq!(dimensions, (16, 16));
    for pixel in pixels.chunks_exact(4) {
        assert_eq!(pixel[3], 255);
        for (channel, expected) in pixel[..3].iter().zip([128i16, 64, 32]) {
            assert!((i16::from(*channel) - expected).abs() <= 3);
        }
    }
}

#[test]
fn unrecognized_input_allows_legacy_fallback() {
    assert!(native_apple::decode(b"not an image").is_none());
}
