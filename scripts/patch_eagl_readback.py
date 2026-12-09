"""Honor EAGL drawable formats, selected buffers and pixel packing state."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/opengles/eagl.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('    // Theoretically this should map formats like:')
    end = source.index('\n    let (width, height) = {', start)
    source = source[:start] + '''    // Native iOS supports RGB565. Keep the format requested by EAGL:
    // an app may allocate a matching multisample buffer itself, and APPLE
    // resolve requires identical color formats on the read/draw targets.
    let rgb565: bool = msg![env; format isEqual:format_rgb565];
    if !rgb565 && !msg![env; format isEqual:format_rgba8] {
        log!("[renderbufferStorage:{:?} fromDrawable:{:?}] Warning: unhandled format {:?}, using RGBA8", target, drawable, format);
    }
    let internalformat = if cfg!(target_os = "ios") && rgb565 {
        gles11::RGB565_OES
    } else {
        gles11::RGBA8_OES
    };
''' + source[end:]
    start = source.index('unsafe fn read_renderbuffer(')
    end = source.index('\n/// Shader-based variant', start)
    source = source[:start] + '''mod oldnewios_readback;
unsafe fn read_renderbuffer(gles: &mut dyn GLES, pixel_buffer: Vec<u8>) -> Option<(Vec<u8>, u32, u32)> {
    oldnewios_readback::read(gles, pixel_buffer)
}
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(path,
        'Some(mut gles) => Some(unsafe { read_renderbuffer(gles.as_mut(), pixels_vec) }),',
        'Some(mut gles) => unsafe { read_renderbuffer(gles.as_mut(), pixels_vec) },')
    replace_once(path, 'let alloc_ok = if needs_fallback {',
        'let alloc_ok = if needs_fallback && internalformat == gles11::RGBA8_OES {')
    replace_once(path, '''                } else {
                    true
                };
                if !alloc_ok {''', '''                } else {
                    !needs_fallback
                };
                if !alloc_ok {''')
    replace_once(path, 'failed to allocate renderbuffer storage (tried RGBA8 and RGBA4)',
        'failed to allocate requested drawable storage (RGBA4 fallback is limited to RGBA8)')
