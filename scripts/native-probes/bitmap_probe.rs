//! Native iOS27 Quartz reference plus guest packed-bitmap row/guard checks.
use crate::{
    frameworks::core_graphics::{
        cg_bitmap_context as bitmap, cg_color_space,
        cg_context::{self, CGContextRef},
        CGPoint, CGRect, CGSize,
    },
    objc::nil,
    Environment,
};
use std::ffi::c_void;
#[repr(C)]
struct NativeRect {
    x: f64,
    y: f64,
    w: f64,
    h: f64,
}
#[link(name = "CoreGraphics", kind = "framework")]
extern "C" {
    #[link_name = "CGColorSpaceCreateDeviceRGB"]
    fn native_space() -> *mut c_void;
    #[link_name = "CGColorSpaceRelease"]
    fn native_space_release(space: *mut c_void);
    #[link_name = "CGBitmapContextCreate"]
    fn native_create(
        data: *mut c_void,
        w: usize,
        h: usize,
        bits: usize,
        row: usize,
        space: *mut c_void,
        info: u32,
    ) -> *mut c_void;
    #[link_name = "CGContextSetRGBFillColor"]
    fn native_color(ctx: *mut c_void, r: f64, g: f64, b: f64, a: f64);
    #[link_name = "CGContextFillRect"]
    fn native_fill(ctx: *mut c_void, rect: NativeRect);
    #[link_name = "CGContextSetAlpha"]
    fn native_alpha(ctx: *mut c_void, alpha: f64);
    #[link_name = "CGContextSetBlendMode"]
    fn native_blend(ctx: *mut c_void, mode: i32);
    #[link_name = "CGContextRelease"]
    fn native_release(ctx: *mut c_void);
}
pub fn run(env: &mut Environment) {
    verify_blends(env);
    let space = cg_color_space::CGColorSpaceCreateDeviceRGB(env);
    let buffer = env.mem.alloc(48);
    let mut native_555_supported = false;
    for (bits, info, bpp, expected) in [
        (5, 0x1006, 2, vec![0x00, 0x7c]),
        (5, 0x3006, 2, vec![0x7c, 0x00]),
        (8, 0x4001, 4, vec![255, 0, 0, 255]),
        (8, 0x2002, 4, vec![0, 0, 255, 255]),
    ] {
        // Native Quartz 32-bit contexts require a word-aligned row stride.
        let row = 4 * bpp;
        env.mem.bytes_at_mut(buffer.cast(), 48).fill(0xa5);
        let context: CGContextRef =
            bitmap::CGBitmapContextCreate(env, buffer, 3, 2, bits, row, space, info);
        assert!(context != nil);
        cg_context::CGContextSetRGBFillColor(env, context, 1.0, 0.0, 0.0, 1.0);
        cg_context::CGContextFillRect(
            env,
            context,
            CGRect {
                origin: CGPoint { x: 0.0, y: 0.0 },
                size: CGSize {
                    width: 3.0,
                    height: 2.0,
                },
            },
        );
        let actual = env.mem.bytes_at(buffer.cast(), 48).to_vec();
        for y in 0..2 {
            for x in 0..3 {
                let offset = (y * row + x * bpp) as usize;
                assert_eq!(&actual[offset..offset + bpp as usize], expected.as_slice());
            }
            let offset = (y * row + 3 * bpp) as usize;
            assert!(actual[offset..offset + bpp as usize]
                .iter()
                .all(|&byte| byte == 0xa5));
        }
        assert!(actual[(row * 2) as usize..]
            .iter()
            .all(|&byte| byte == 0xa5));
        let image = bitmap::CGBitmapContextCreateImage(env, context);
        assert!(image != nil);
        let pixels =
            crate::frameworks::core_graphics::cg_image::borrow_image(&env.objc, image).pixels();
        assert!(pixels
            .chunks_exact(4)
            .all(|pixel| pixel == [255, 0, 0, 255]));
        crate::frameworks::core_graphics::cg_image::CGImageRelease(env, image);
        cg_context::CGContextRelease(env, context);
        let mut reference = vec![0xa5u8; 48];
        unsafe {
            let native_space = native_space();
            let native = native_create(
                reference.as_mut_ptr().cast(),
                3,
                2,
                bits as usize,
                row as usize,
                native_space,
                info,
            );
            if native.is_null() {
                assert_eq!(bits, 5, "iOS27 must support RGBA/BGRA reference formats");
            } else {
                native_555_supported |= bits == 5;
                native_color(native, 1.0, 0.0, 0.0, 1.0);
                native_fill(
                    native,
                    NativeRect {
                        x: 0.0,
                        y: 0.0,
                        w: 3.0,
                        h: 2.0,
                    },
                );
                for y in 0..2 {
                    for x in 0..3 {
                        let at = (y * row + x * bpp) as usize;
                        if bits == 5 {
                            let read = |bytes: &[u8]| {
                                if info == 0x1006 {
                                    u16::from_le_bytes([bytes[0], bytes[1]])
                                } else {
                                    u16::from_be_bytes([bytes[0], bytes[1]])
                                }
                            };
                            assert_eq!(
                                read(&reference[at..]) & 0x7fff,
                                read(&actual[at..]) & 0x7fff
                            );
                        } else {
                            assert_eq!(&reference[at..at + 4], &actual[at..at + 4]);
                        }
                    }
                }
                native_release(native);
            }
            native_space_release(native_space);
        }
    }
    assert!(bitmap::CGBitmapContextCreate(env, buffer, 3, 2, 5, 5, space, 0x1006) == nil);
    assert!(bitmap::CGBitmapContextCreate(env, buffer, 3, 2, 16, 24, space, 0x4001) == nil);
    assert!(bitmap::CGBitmapContextCreate(env, buffer, u32::MAX, 2, 8, 0, space, 0x4001) == nil);
    env.mem.free(buffer);
    cg_color_space::CGColorSpaceRelease(env, space);
    eprintln!("[CI-BITMAP-TEST] native iOS27 RGBA/BGRA Quartz reference, packed RGB555 byte order, row padding, external-buffer guards, image snapshots and invalid-layout rejection passed; modern Quartz RGB555 available={native_555_supported}");
}

fn verify_blends(env: &mut Environment) {
    let space = cg_color_space::CGColorSpaceCreateDeviceRGB(env);
    let buffer = env.mem.alloc(32);
    let mut failures = Vec::new();
    for info in [0x4001u32, 0x2002u32] {
        for mode in 0..=27i32 {
            for alpha in [0.0f32, 0.4, 1.0] {
                env.mem.bytes_at_mut(buffer.cast(), 32).fill(0);
                let guest = bitmap::CGBitmapContextCreate(env, buffer, 2, 2, 8, 12, space, info);
                let mut native = [0u8; 32];
                unsafe {
                    let colors = native_space();
                    let reference =
                        native_create(native.as_mut_ptr().cast(), 2, 2, 8, 12, colors, info);
                    assert!(!reference.is_null());
                    native_color(reference, 0.1, 0.2, 0.3, 0.6);
                    native_fill(
                        reference,
                        NativeRect {
                            x: 0.0,
                            y: 0.0,
                            w: 2.0,
                            h: 2.0,
                        },
                    );
                    native_alpha(reference, alpha as f64);
                    native_blend(reference, mode);
                    native_color(reference, 0.8, 0.1, 0.6, 0.7);
                    native_fill(
                        reference,
                        NativeRect {
                            x: 0.0,
                            y: 0.0,
                            w: 2.0,
                            h: 2.0,
                        },
                    );
                    native_release(reference);
                    native_space_release(colors);
                }
                let rect = CGRect {
                    origin: CGPoint::default(),
                    size: CGSize {
                        width: 2.0,
                        height: 2.0,
                    },
                };
                cg_context::CGContextSetRGBFillColor(env, guest, 0.1, 0.2, 0.3, 0.6);
                cg_context::CGContextFillRect(env, guest, rect);
                cg_context::CGContextSetAlpha(env, guest, alpha);
                cg_context::CGContextSetBlendMode(env, guest, mode);
                cg_context::CGContextSetRGBFillColor(env, guest, 0.8, 0.1, 0.6, 0.7);
                cg_context::CGContextFillRect(env, guest, rect);
                let actual = env.mem.bytes_at(buffer.cast(), 32);
                if actual.iter().zip(native).any(|(a, b)| a.abs_diff(b) > 1) {
                    failures.push(format!("info={info:#x} mode={mode} alpha={alpha} actual={actual:?} expected={native:?}"));
                }
                cg_context::CGContextRelease(env, guest);
            }
        }
    }
    env.mem.free(buffer);
    cg_color_space::CGColorSpaceRelease(env, space);
    for error in &failures {
        eprintln!("[CI-BITMAP-BLENDS-FAILED] {error}");
    }
    assert!(
        failures.is_empty(),
        "{} Quartz blend/alpha cases differed",
        failures.len()
    );
    eprintln!("[CI-BITMAP-BLENDS] 28 Quartz modes, three global alpha values, RGBA/BGRA and row/outer guards matched independent native CoreGraphics");
}
