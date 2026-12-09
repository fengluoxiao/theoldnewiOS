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

    # The shader presenter shares the app's native context. Its temporary
    # FRAMEBUFFER bindings change READ as well as DRAW on APPLE multisample
    # contexts; restoring only the aliased DRAW binding corrupts app state.
    source = path.read_text(encoding='utf-8')
    start = source.index('unsafe fn present_renderbuffer_es2(')
    end = source.index('\nthread_local!', start)
    fragment = source[start:end]
    before = '    gles.GetIntegerv(gles2::FRAMEBUFFER_BINDING, &mut old_framebuffer);'
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, before + '''
    let old_read_framebuffer = if oldnewios_readback::has_split_bindings(gles) {
        Some(get_int(gles, 0x8caa) as GLuint)
    } else { None };
''')
    before = 'gles.BindFramebuffer(gles2::FRAMEBUFFER, old_framebuffer as GLuint);'
    assert fragment.count(before) == 2
    fragment = fragment.replace(before, before + '''
        if let Some(read) = old_read_framebuffer {
            gles.BindFramebuffer(0x8ca8, read);
        }''')
    before = '            pixels.resize(byte_count, 0);'
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, before + '''
            // The private RGBA vector is tightly packed, regardless of the
            // guest's pack/unpack alignment (e.g. odd-width rows with 8).
            let old_pack = get_int(gles, gles2::PACK_ALIGNMENT);
            let old_unpack = get_int(gles, gles2::UNPACK_ALIGNMENT);
            gles.PixelStorei(gles2::PACK_ALIGNMENT, 1);
            gles.PixelStorei(gles2::UNPACK_ALIGNMENT, 1);
''')
    before = '''                pixels.as_ptr().cast(),
            );'''
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, before + '''
            gles.PixelStorei(gles2::PACK_ALIGNMENT, old_pack);
            gles.PixelStorei(gles2::UNPACK_ALIGNMENT, old_unpack);
''')
    source = source[:start] + fragment + source[end:]
    start = source.index('unsafe fn present_renderbuffer(env:')
    fragment = source[start:]
    before = '    if gles.is_es2() {'
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, '''    let present_bindings = oldnewios_readback::PresentBindings::capture(gles);
''' + before)
    before = '''        env.window.as_ref().unwrap().swap_window();
        return;'''
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, '''        env.window.as_ref().unwrap().swap_window();
        let mut gles_boxed = gles_ctx.make_current(env.window.as_mut().unwrap());
        present_bindings.restore(gles_boxed.as_mut());
        return;''')
    before = '    gles.BindFramebufferOES(gles11::FRAMEBUFFER_OES, old_framebuffer);'
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, before + '\n    present_bindings.restore(gles);')
    source = source[:start] + fragment
    path.write_text(source, encoding='utf-8', newline='\n')
