/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Native Quartz honors bitmap byte order, CTM, global alpha and blend operators.
use super::*;
pub(crate) fn text(env:&mut Environment,context:CGContextRef,font:u64,kind:u32,operation:u32,
    glyphs:&[u16],locations:&[f32])->bool {
    #[cfg(not(target_os="ios"))]
    {let _=(env,context,font,kind,operation,glyphs,locations);false}
    #[cfg(target_os="ios")]
    {
        let h=env.objc.borrow::<CGContextHostObject>(context);
        let CGContextSubclass::CGBitmapContext(data)=h.subclass;
        let t=h.transform;let m=h.text_transform.unwrap_or(CGAffineTransformIdentity);
        let f=h.rgb_fill_color;let s=h.rgb_stroke_color;let shadow=h.shadow;
        let state=[t.a,t.b,t.c,t.d,t.tx,t.ty,m.a,m.b,m.c,m.d,m.tx,m.ty,
            f.0,f.1,f.2,f.3,s.0,s.1,s.2,s.3,h.alpha,h.font_size,h.character_spacing,h.line_width,
            shadow.offset_x,shadow.offset_y,shadow.blur,shadow.color.0,shadow.color.1,shadow.color.2,shadow.color.3];
        let (mode,blend,intent)=(h.text_drawing_mode,h.blend_mode,h.rendering_intent);
        let Some(length)=data.bytes_per_row.checked_mul(data.height)else{return true;};
        let output=env.mem.bytes_at_mut(data.data.cast(),length).as_mut_ptr();
        let mut position=[m.tx,m.ty];
        extern "C" {
            fn oldnewios_ct_draw(font:u64,kind:u32,pixels:*mut u8,width:u32,height:u32,row:u32,bits:u32,info:u32,
                gray:i32,state:*const f32,mode:i32,blend:i32,shadow:i32,intent:i32,operation:u32,
                glyphs:*const u16,locations:*const f32,count:u32,position:*mut f32)->i32;
        }
        let success=unsafe{oldnewios_ct_draw(font,kind,output,data.width,data.height,data.bytes_per_row,
            data.bits_per_component,data.bitmap_info,i32::from(data.color_space==kCGColorSpaceGenericGray),
            state.as_ptr(),mode,blend,i32::from(shadow.enabled),intent,operation,glyphs.as_ptr(),locations.as_ptr(),
            glyphs.len()as u32,position.as_mut_ptr())!=0};
        if success {
            let h=env.objc.borrow_mut::<CGContextHostObject>(context);
            let m=h.text_transform.get_or_insert(CGAffineTransformIdentity);m.tx=position[0];m.ty=position[1];
        }
        success
    }
}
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
