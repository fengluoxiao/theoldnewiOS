/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Immutable cap metadata; modern UIKit supplies cap/orientation rasterization.
use super::*;
use crate::mem::MutPtr;
use crate::frameworks::{core_graphics::cg_context as context, uikit::ui_geometry::UIEdgeInsets};

#[derive(Default)]
pub(super) struct State {
    caps: Option<UIEdgeInsets>,
    mode: i32,
    flips_rtl: bool,
    artwork_catalog: MutPtr<id>,
    // One output per immutable image, replaced on resize.
    raster: Option<(CGSize, f32, bool, CGImageRef)>,
}
pub(super) fn copy_style(env: &mut Environment, source: id, destination: id) {
    let state = &env.objc.borrow::<UIImageHostObject>(source).resizable;
    let (caps, mode, flips_rtl) = (state.caps, state.mode, state.flips_rtl);
    let state = &mut env
        .objc
        .borrow_mut::<UIImageHostObject>(destination)
        .resizable;
    state.caps = caps;
    state.mode = mode;
    state.flips_rtl = flips_rtl;
    let catalog=artwork_catalog(env,source);set_artwork_catalog(env,destination,catalog);
}
pub(super) fn create(env: &mut Environment, this: id, caps: UIEdgeInsets, mode: i32) -> id {
    assert!(matches!(mode, 0 | 1), "Invalid UIImageResizingMode");
    assert!(
        [caps.top, caps.left, caps.bottom, caps.right]
            .iter()
            .all(|v| v.is_finite() && *v >= 0.0),
        "Invalid UIImage cap insets"
    );
    let h = env.objc.borrow::<UIImageHostObject>(this);
    let (cg, scale, orientation, flips_rtl) = (h.cg_image, h.scale, h.orientation, h.resizable.flips_rtl);
    let image: id = msg_class![env; UIImage alloc];
    let image: id = msg![env; image initWithCGImage:cg scale:scale orientation:orientation];
    if image != nil {
        let h = env.objc.borrow_mut::<UIImageHostObject>(image);
        h.left_cap_width = caps.left as i32;
        h.top_cap_height = caps.top as i32;
        h.resizable.caps = Some(caps);
        h.resizable.mode = mode;
        h.resizable.flips_rtl = flips_rtl;
        let catalog=artwork_catalog(env,this);set_artwork_catalog(env,image,catalog);
    }
    autorelease(env, image)
}
pub(super) fn legacy(env: &mut Environment, this: id, left: i32, top: i32) -> id {
    let size: CGSize = msg![env; this size];
    // Zero legacy caps stretch the entire axis rather than its first pixel.
    let caps = UIEdgeInsets {
        top: (top as f32).max(0.0),
        left: (left as f32).max(0.0),
        bottom: if top > 0 {
            (size.height - top as f32 - 1.0).max(0.0)
        } else {
            0.0
        },
        right: if left > 0 {
            (size.width - left as f32 - 1.0).max(0.0)
        } else {
            0.0
        },
    };
    create(env, this, caps, 1)
}
pub(super) fn caps(env: &Environment, this: id) -> UIEdgeInsets {
    env.objc
        .borrow::<UIImageHostObject>(this)
        .resizable
        .caps
        .unwrap_or_default()
}
pub(super) fn mode(env: &Environment, this: id) -> i32 {
    env.objc.borrow::<UIImageHostObject>(this).resizable.mode
}
pub(super) fn flips_rtl(env:&Environment,this:id)->bool{env.objc.borrow::<UIImageHostObject>(this).resizable.flips_rtl}
pub(super) fn artwork_catalog(env:&mut Environment,this:id)->id{
    let slot=env.objc.borrow::<UIImageHostObject>(this).resizable.artwork_catalog;
    if slot.is_null(){return nil;}
    let catalog=crate::objc::weak::objc_loadWeakRetained(env,slot);autorelease(env,catalog)
}
pub(super) fn set_artwork_catalog(env:&mut Environment,this:id,catalog:id){
    let mut slot=env.objc.borrow::<UIImageHostObject>(this).resizable.artwork_catalog;
    if slot.is_null(){slot=env.mem.alloc_and_write(nil);crate::objc::weak::objc_initWeak(env,slot,catalog);env.objc.borrow_mut::<UIImageHostObject>(this).resizable.artwork_catalog=slot;}
    else{crate::objc::weak::objc_storeWeak(env,slot,catalog);}
}
pub(super) fn rtl_image(env:&mut Environment,this:id)->id {
    let h=env.objc.borrow::<UIImageHostObject>(this);let(cg,scale,orientation)=(h.cg_image,h.scale,h.orientation);
    let image:id=msg_class![env;UIImage imageWithCGImage:cg scale:scale orientation:orientation];
    if image==nil{return nil;}
    copy_style(env,this,image);env.objc.borrow_mut::<UIImageHostObject>(image).resizable.flips_rtl=true;image
}
pub(crate) fn needs_raster(env: &Environment, this: id) -> bool {
    this != nil
        && env
            .objc
            .get_host_object(this)
            .and_then(|o| o.as_any().downcast_ref::<UIImageHostObject>())
            .is_some_and(|h| h.resizable.caps.is_some() || h.orientation != 0 || h.resizable.flips_rtl)
}
/// Borrowed CGImage, owned by UIImage until its next size/scale or dealloc.
pub(crate) fn raster(env: &mut Environment, this: id, size: CGSize, scale: f32) -> CGImageRef {
    #[cfg(target_os="ios")]
    let rtl=unsafe{extern "C"{fn oldnewios_image_layout_direction()->i32;}oldnewios_image_layout_direction()!=0};
    #[cfg(not(target_os="ios"))]
    let rtl=false;
    let h = env.objc.borrow::<UIImageHostObject>(this);
    let mirror=rtl&&h.resizable.flips_rtl;
    if let Some((previous, factor, previous_mirror, image)) = h.resizable.raster {
        if previous == size && factor == scale && previous_mirror==mirror {
            return image;
        }
    }
    let (cg, image_scale, orientation, caps, mode) = (
        h.cg_image,
        h.scale,
        h.orientation,
        h.resizable.caps,
        h.resizable.mode,
    );
    if cg == nil
        || ![size.width, size.height, scale]
            .iter()
            .all(|v| v.is_finite() && *v > 0.0)
    {
        return nil;
    }
    let source = cg_image::borrow_image(&env.objc, cg);
    let (w, h) = source.dimensions();
    let ow = (size.width * scale).ceil() as u32;
    let oh = (size.height * scale).ceil() as u32;
    let Some(length) = ow.checked_mul(oh).and_then(|v| v.checked_mul(4)) else {
        return nil;
    };
    let mut pixels = vec![0u8; length as usize];
    #[cfg(target_os = "ios")]
    let ok = unsafe {
        extern "C" {
            fn oldnewios_image_raster(
                input: *const u8,
                w: u32,
                h: u32,
                image_scale: f32,
                orientation: i32,
                caps: *const f32,
                mode: i32,
                mirror: i32,
                width: f32,
                height: f32,
                scale: f32,
                output: *mut u8,
                length: usize,
            ) -> i32;
        }
        let values = caps.map(|v| [v.top, v.left, v.bottom, v.right]);
        oldnewios_image_raster(
            source.pixels().as_ptr(),
            w,
            h,
            image_scale,
            orientation,
            values.as_ref().map_or(std::ptr::null(), |v| v.as_ptr()),
            mode,
            mirror as i32,
            size.width,
            size.height,
            scale,
            pixels.as_mut_ptr(),
            pixels.len(),
        ) != 0
    };
    #[cfg(not(target_os = "ios"))]
    let ok = {
        let _ = (source, image_scale, orientation, caps, mode, &mut pixels);
        false
    };
    if !ok {
        return nil;
    }
    let image = cg_image::from_image(env, Image::from_pixel_vec(pixels, (ow, oh)));
    let old = env
        .objc
        .borrow_mut::<UIImageHostObject>(this)
        .resizable
        .raster
        .replace((size, scale, mirror, image));
    if let Some((_, _, _, old)) = old {
        CGImageRelease(env, old);
    }
    image
}
pub(super) fn draw(env: &mut Environment, this: id, rect: CGRect, blend: Option<(i32, f32)>) {
    let target = UIGraphicsGetCurrentContext(env);
    if target == nil
        || ![
            rect.origin.x,
            rect.origin.y,
            rect.size.width,
            rect.size.height,
        ]
        .iter()
        .all(|v| v.is_finite())
        || rect.size.width <= 0.0
        || rect.size.height <= 0.0
    {
        return;
    }
    let cg = if needs_raster(env, this) {
        let transform = context::CGContextGetCTM(env, target);
        let scale = (transform.a.hypot(transform.b)).max(transform.c.hypot(transform.d));
        raster(env, this, rect.size, scale)
    } else {
        env.objc.borrow::<UIImageHostObject>(this).cg_image
    };
    if cg == nil {
        return;
    }
    context::CGContextSaveGState(env, target);
    if let Some((mode, alpha)) = blend {
        context::CGContextSetBlendMode(env, target, mode);
        context::CGContextSetAlpha(env, target, alpha);
    }
    // UIImage has top-left rows; CGImage drawing has the opposite row direction.
    context::CGContextTranslateCTM(env, target, rect.origin.x, rect.origin.y + rect.size.height);
    context::CGContextScaleCTM(env, target, 1.0, -1.0);
    CGContextDrawImage(
        env,
        target,
        CGRect {
            origin: CGPoint::default(),
            size: rect.size,
        },
        cg,
    );
    context::CGContextRestoreGState(env, target);
}
pub(super) fn dispose(env: &mut Environment, this: id) {
    let slot=std::mem::take(&mut env.objc.borrow_mut::<UIImageHostObject>(this).resizable.artwork_catalog);
    if !slot.is_null(){crate::objc::weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());}
    if let Some((_, _, _, image)) = env
        .objc
        .borrow_mut::<UIImageHostObject>(this)
        .resizable
        .raster
        .take()
    {
        CGImageRelease(env, image);
    }
}
