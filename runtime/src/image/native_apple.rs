/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Host ImageIO decoding. Guest pointers/objects never cross this boundary.
use std::ffi::c_void;

type Ref = *const c_void;

#[repr(C)]
struct Point {
    x: f64,
    y: f64,
}
#[repr(C)]
struct Size {
    width: f64,
    height: f64,
}
#[repr(C)]
struct Rect {
    origin: Point,
    size: Size,
}

#[link(name = "CoreFoundation", kind = "framework")]
extern "C" {
    static kCFAllocatorNull: Ref;
    fn CFDataCreateWithBytesNoCopy(
        allocator: Ref,
        bytes: *const u8,
        length: isize,
        deallocator: Ref,
    ) -> Ref;
    fn CFRelease(object: Ref);
}
#[link(name = "ImageIO", kind = "framework")]
extern "C" {
    fn CGImageSourceCreateWithData(data: Ref, options: Ref) -> Ref;
    fn CGImageSourceCreateImageAtIndex(source: Ref, index: usize, options: Ref) -> Ref;
}
#[link(name = "CoreGraphics", kind = "framework")]
extern "C" {
    static kCGColorSpaceSRGB: Ref;
    fn CGColorSpaceCreateWithName(name: Ref) -> Ref;
    fn CGColorSpaceRelease(space: Ref);
    fn CGImageGetWidth(image: Ref) -> usize;
    fn CGImageGetHeight(image: Ref) -> usize;
    fn CGImageRelease(image: Ref);
    fn CGBitmapContextCreate(
        data: *mut c_void,
        width: usize,
        height: usize,
        bits_per_component: usize,
        bytes_per_row: usize,
        space: Ref,
        bitmap_info: u32,
    ) -> Ref;
    fn CGContextDrawImage(context: Ref, rect: Rect, image: Ref);
    fn CGContextRelease(context: Ref);
}

struct Owned {
    object: Ref,
    release: unsafe extern "C" fn(Ref),
}
impl Owned {
    fn new(object: Ref, release: unsafe extern "C" fn(Ref)) -> Option<Self> {
        if object.is_null() {
            None
        } else {
            Some(Self { object, release })
        }
    }
}
impl Drop for Owned {
    fn drop(&mut self) {
        unsafe {
            (self.release)(self.object);
        }
    }
}

/// Return top-to-bottom sRGB RGBA8 with premultiplied alpha, matching Image.
/// Unsupported data returns None so the caller can try its legacy decoder.
pub fn decode(bytes: &[u8]) -> Option<(Vec<u8>, (u32, u32))> {
    let null = std::ptr::null();
    let length = isize::try_from(bytes.len()).ok()?;
    unsafe {
        // Borrow the encoded bytes for this call instead of copying them into
        // CFData. All native objects are released before the borrow ends.
        let data = Owned::new(
            CFDataCreateWithBytesNoCopy(null, bytes.as_ptr(), length, kCFAllocatorNull),
            CFRelease,
        )?;
        let source = Owned::new(CGImageSourceCreateWithData(data.object, null), CFRelease)?;
        let image = Owned::new(
            CGImageSourceCreateImageAtIndex(source.object, 0, null),
            CGImageRelease,
        )?;
        let width = CGImageGetWidth(image.object);
        let height = CGImageGetHeight(image.object);
        let dimensions = (u32::try_from(width).ok()?, u32::try_from(height).ok()?);
        let stride = width.checked_mul(4)?;
        let size = stride.checked_mul(height)?;
        if size == 0 {
            return None;
        }
        let mut pixels = Vec::new();
        pixels.try_reserve_exact(size).ok()?;
        pixels.resize(size, 0u8);
        let space = Owned::new(
            CGColorSpaceCreateWithName(kCGColorSpaceSRGB),
            CGColorSpaceRelease,
        )?;
        // kCGBitmapByteOrder32Big | kCGImageAlphaPremultipliedLast: RGBA.
        let context = Owned::new(
            CGBitmapContextCreate(
                pixels.as_mut_ptr().cast(),
                width,
                height,
                8,
                stride,
                space.object,
                0x4001,
            ),
            CGContextRelease,
        )?;
        CGContextDrawImage(
            context.object,
            Rect {
                origin: Point { x: 0.0, y: 0.0 },
                size: Size {
                    width: width as f64,
                    height: height as f64,
                },
            },
            image.object,
        );
        drop(context);
        Some((pixels, dimensions))
    }
}
