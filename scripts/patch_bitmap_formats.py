"""Preserve packed Quartz pixel sizes, byte order and external row bounds."""

def apply(root, replace_once):
    path=root/'src/frameworks/core_graphics/cg_bitmap_context.rs'
    replace_once(path, 'use super::cg_affine_transform::', 'mod oldnewios_pixels;\nuse super::cg_affine_transform::')
    replace_once(path, '    alpha_info: CGImageAlphaInfo,', '    alpha_info: CGImageAlphaInfo,\n    layout: oldnewios_pixels::Layout,')
    source=path.read_text(encoding='utf-8')
    start=source.index('    let component_count = match color_space_name {')
    end=source.index('    let host_object = CGContextHostObject {',start)
    source=source[:start]+'''    let gray = color_space_name == kCGColorSpaceGenericGray;
    if !gray && color_space_name != kCGColorSpaceGenericRGB { return crate::objc::nil; }
    let Some(layout) = oldnewios_pixels::Layout::parse(gray,bits_per_component,bitmap_info) else {
        log!("Unsupported Quartz bitmap bits={} info={:#x}; returning NULL",bits_per_component,bitmap_info);
        return crate::objc::nil;
    };
    if width==0 || height==0 { return crate::objc::nil; }
    let Some(minimum_row) = width.checked_mul(layout.size() as u32) else { return crate::objc::nil; };
    let bytes_per_row=if bytes_per_row==0 {minimum_row}else{bytes_per_row};
    if bytes_per_row < minimum_row { return crate::objc::nil; }
    let Some(total_size)=bytes_per_row.checked_mul(height) else { return crate::objc::nil; };
    let color_space=color_space_name;
    let (data,data_is_owned)=if data.is_null() {
        (env.mem.alloc(total_size),true)
    } else {
        if env.mem.get_bytes_fallible(data.cast_const(),total_size).is_none() { return crate::objc::nil; }
        (data,false)
    };

'''+source[end:]
    source=source.replace('            alpha_info: bitmap_info & kCGBitmapAlphaInfoMask,','            alpha_info: bitmap_info & kCGBitmapAlphaInfoMask,\n            layout,')
    a=source.index('    if bitmap_data.bits_per_component != 8 {');b=source.index('    let bpp = bytes_per_pixel',a)
    source=source[:a]+source[b:]
    a=source.index('    let (r_offset, g_offset, b_offset, a_offset) = pixel_offsets(&bitmap_data);')
    b=source.index('    cg_image::from_image(',a)
    source=source[:a]+'''    for y in 0..bitmap_data.height {
        let row_start=(y*bitmap_data.bytes_per_row) as usize;
        for x in 0..bitmap_data.width {
            let offset=row_start+x as usize*bpp;
            let pixel=bitmap_data.layout.read(&raw_pixels[offset..]).unwrap_or([0;4]);
            normalized_pixels.extend_from_slice(&pixel);
        }
    }

'''+source[b:]
    a=source.index('fn components_for_rgb(');b=source.index("fn get_pixels<'a>",a)
    source=source[:a]+'''fn bytes_per_pixel(data: &CGBitmapContextData) -> GuestUSize {
    data.layout.size() as GuestUSize
}

'''+source[b:]
    a=source.index('fn pixel_offsets(');b=source.index('fn put_pixel(',a)
    source=source[:a]+'''fn get_pixel(data:&CGBitmapContextData,pixels:&mut [u8],offset:usize)->(f32,f32,f32,f32) {
    let pixel=pixels.get(offset..).and_then(|bytes|data.layout.read(bytes)).unwrap_or([0;4]);
    (gamma_decode(pixel[0] as f32/255.0),gamma_decode(pixel[1] as f32/255.0),
     gamma_decode(pixel[2] as f32/255.0),pixel[3] as f32/255.0)
}

'''+source[b:]
    a=source.index('    let pixel_offset = pixel_offsets(data);');b=source.index('\npub struct CGBitmapContextDrawer',a)
    source=source[:a]+'''    let rgba=[(r*255.0) as u8,(g*255.0) as u8,(b*255.0) as u8,(a*255.0) as u8];
    if let Some(bytes)=pixels.get_mut(first_component_idx..) {
        data.layout.write(bytes,rgba,data.alpha_info==kCGImageAlphaOnly);
    }
}
'''+source[b:]
    path.write_text(source,encoding='utf-8',newline='\n')
