/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Source-in template coloring preserves alpha, scale and orientation.
use super::*;
use crate::frameworks::core_graphics::cg_color::{self, CGColorRef};

pub(super) fn tinted(env: &mut Environment, this: id, color: id) -> id {
    if color == nil {
        return nil;
    }
    let color: CGColorRef = msg![env;color CGColor];
    let (r, g, b, a) = cg_color::to_rgba(&env.objc, color);
    let source = env.objc.borrow::<UIImageHostObject>(this);
    let (cg, scale, orientation, left, top) = (
        source.cg_image,
        source.scale,
        source.orientation,
        source.left_cap_width,
        source.top_cap_height,
    );
    if cg == nil {
        return nil;
    }
    let source = cg_image::borrow_image(&env.objc, cg);
    let dimensions = source.dimensions();
    let mut pixels = source.pixels().to_vec();
    for pixel in pixels.chunks_exact_mut(4) {
        let alpha = pixel[3] as f32 * a.clamp(0.0, 1.0);
        pixel[0] = (r.clamp(0.0, 1.0) * alpha).round() as u8;
        pixel[1] = (g.clamp(0.0, 1.0) * alpha).round() as u8;
        pixel[2] = (b.clamp(0.0, 1.0) * alpha).round() as u8;
        pixel[3] = alpha.round() as u8;
    }
    let cg = cg_image::from_image(env, Image::from_pixel_vec(pixels, dimensions));
    let image: id = msg_class![env;UIImage imageWithCGImage:cg scale:scale orientation:orientation];
    CGImageRelease(env, cg);
    let output = env.objc.borrow_mut::<UIImageHostObject>(image);
    output.left_cap_width = left;
    output.top_cap_height = top;
    image
}
