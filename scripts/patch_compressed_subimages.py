"""Forward compressed texture updates to the native ES2/ES3 driver."""


def apply(root, replace_once):
    for backend, api in [('gles2_native', 'gles2'), ('gles3_native', 'gles30')]:
        path = root / 'src/gles' / (backend + '.rs')
        before = '    unsafe fn CopyTexImage2D('
        replace_once(path, before, '''    unsafe fn CompressedTexSubImage2D(
        &mut self, target: GLenum, level: GLint, xoffset: GLint, yoffset: GLint,
        width: GLsizei, height: GLsizei, format: GLenum, image_size: GLsizei, data: *const GLvoid,
    ) {
        ''' + api + '''::CompressedTexSubImage2D(
            target, level, xoffset, yoffset, width, height, format, image_size, data,
        )
    }

''' + before)
    path = root / 'src/frameworks/opengles/gles_guest.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('        let data = mem', source.index('fn glCompressedTexSubImage2D('))
    end = source.index('        gles.CompressedTexSubImage2D(', start)
    source = source[:start] + '''        let mut unpack_buffer = 0;
        if gles.is_es3() { gles.GetIntegerv(0x88ef /* PIXEL_UNPACK_BUFFER_BINDING */, &mut unpack_buffer); }
        let data = if unpack_buffer != 0 {
            // With a PBO this value is an offset, including offset zero.
            data.to_bits() as usize as *const GLvoid
        } else if data.is_null() || image_size <= 0 {
            std::ptr::null()
        } else {
            mem.bytes_at(data.cast::<u8>(), image_size as u32).as_ptr().cast()
        };
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
