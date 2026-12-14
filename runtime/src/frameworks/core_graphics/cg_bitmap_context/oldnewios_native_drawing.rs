/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Native Quartz honors bitmap byte order, CTM, global alpha and blend operators.
use super::*;
pub(super) fn draw(
    env: &mut Environment,
    context: CGContextRef,
    rect: CGRect,
    image: Option<CGImageRef>,
    clear: bool,
) -> bool {
    #[cfg(not(target_os = "ios"))]
    {
        let _ = (env, context, rect, image, clear);
        false
    }
    #[cfg(target_os = "ios")]
    {
        if context.is_null() {
            return true;
        }
        if image.is_some_and(|v| v.is_null()) {
            return true;
        }
        let h = env.objc.borrow::<CGContextHostObject>(context);
        let CGContextSubclass::CGBitmapContext(data) = h.subclass;
        let t = h.transform;
        let c = h.rgb_fill_color;
        let state = [t.a, t.b, t.c, t.d, t.tx, t.ty, c.0, c.1, c.2, c.3, h.alpha];
        let (blend, interpolation) = (h.blend_mode, h.interpolation_quality);
        let source = image.map(|v| cg_image::borrow_image(&env.objc, v));
        let (input, w, h) = source.map_or((std::ptr::null(), 0, 0), |v| {
            let (w, h) = v.dimensions();
            (v.pixels().as_ptr(), w, h)
        });
        let output = env
            .mem
            .bytes_at_mut(data.data.cast(), data.bytes_per_row * data.height)
            .as_mut_ptr();
        let rect = [
            rect.origin.x,
            rect.origin.y,
            rect.size.width,
            rect.size.height,
        ];
        extern "C" {
            fn oldnewios_bitmap_draw(
                pixels: *mut u8,
                width: u32,
                height: u32,
                row: u32,
                bits: u32,
                info: u32,
                gray: i32,
                state: *const f32,
                rect: *const f32,
                blend: i32,
                interpolation: i32,
                operation: i32,
                source: *const u8,
                source_width: u32,
                source_height: u32,
            ) -> i32;
        }
        unsafe {
            oldnewios_bitmap_draw(
                output,
                data.width,
                data.height,
                data.bytes_per_row,
                data.bits_per_component,
                data.bitmap_info,
                i32::from(data.color_space == kCGColorSpaceGenericGray),
                state.as_ptr(),
                rect.as_ptr(),
                blend,
                interpolation,
                if clear {
                    2
                } else if image.is_none() {
                    1
                } else {
                    0
                },
                input,
                w,
                h,
            ) != 0
        }
    }
}
