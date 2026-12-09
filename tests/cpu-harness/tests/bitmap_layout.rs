#[path = "../../../runtime/src/frameworks/core_graphics/cg_bitmap_context/oldnewios_pixels.rs"]
mod pixels;
use pixels::Layout;
#[test]
fn packed_rgb555_preserves_every_color_and_stays_inside_two_bytes() {
    for info in [0x1006, 0x3006] {
        let layout = Layout::parse(false, 5, info).unwrap();
        assert_eq!(layout.size(), 2);
        for word in 0..=0x7fffu16 {
            let raw = if info == 0x1006 {
                word.to_le_bytes()
            } else {
                word.to_be_bytes()
            };
            let rgba = layout.read(&raw).unwrap();
            let mut output = [0xa5; 4];
            assert!(layout.write(&mut output[..2], rgba, false));
            assert_eq!(&output[..2], &raw);
            assert_eq!(&output[2..], &[0xa5; 2]);
        }
    }
}
#[test]
fn quartz_channel_orders_reject_bad_depths_and_short_pixels() {
    for (info, expected) in [
        (0x4001, [10, 20, 30, 40]),
        (0x2001, [40, 30, 20, 10]),
        (0x4002, [40, 10, 20, 30]),
        (0x2002, [30, 20, 10, 40]),
    ] {
        let layout = Layout::parse(false, 8, info).unwrap();
        let mut output = [0xa5; 4];
        assert!(layout.write(&mut output, [10, 20, 30, 40], false));
        assert_eq!(output, expected);
        assert_eq!(layout.read(&output), Some([10, 20, 30, 40]));
        assert!(!layout.write(&mut output[..3], [0; 4], false));
        assert!(layout.read(&output[..3]).is_none());
    }
    for (gray, bits, info) in [
        (false, 5, 1),
        (false, 16, 1),
        (false, 8, 0x1001),
        (true, 5, 6),
        (false, 8, 0x101),
        (false, 8, 31),
    ] {
        assert!(Layout::parse(gray, bits, info).is_none());
    }
}
