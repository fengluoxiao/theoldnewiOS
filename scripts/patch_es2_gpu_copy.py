"""Keep ordinary iOS ES2 presentation copies and storage on the GPU."""


def apply(root, replace_once):
    path = root / 'src/frameworks/opengles/eagl.rs'
    replace_once(path, 'struct Es2PresentCache {\n    program:',
        'struct Es2PresentCache {\n    copy_storage: Option<(GLsizei, GLsizei, GLenum)>,\n    program:')
    replace_once(path, '    unsafe fn destroy(&mut self, gles: &mut dyn GLES) {\n        if let Some(objects)',
        '    unsafe fn destroy(&mut self, gles: &mut dyn GLES) {\n        self.copy_storage = None;\n        if let Some(objects)')
    source = path.read_text(encoding='utf-8')
    start = source.index('unsafe fn present_renderbuffer_es2(')
    end = source.index('\n#[derive(Copy, Clone)]\nstruct PresentProgram', start)
    part = source[start:end]
    before = '''    gles.Finish();
    if cfg!(target_os = "ios") {
        let byte_count'''
    assert part.count(before) == 1
    part = part.replace(before, '''    let mut source_format = 0;
    gles.GetRenderbufferParameteriv(gles2::RENDERBUFFER, 0x8d44, &mut source_format);
    let copy_format = match source_format as GLenum {
        0x8d62 | 0x8051 => Some(gles2::RGB), // RGB565 / RGB8
        0x8058 | 0x8056 | 0x8057 => Some(gles2::RGBA), // RGBA8 / RGBA4 / RGB5_A1
        _ => None,
    };
    if let Some(format) = copy_format.filter(|_| cfg!(target_os = "ios")) {
        let storage = (width, height, format);
        if cache.copy_storage != Some(storage) {
            gles.TexImage2D(gles2::TEXTURE_2D, 0, format as GLint, width, height,
                0, format, gles2::UNSIGNED_BYTE, std::ptr::null());
            cache.copy_storage = Some(storage);
        }
        // GL orders this copy after the guest's draws. A CPU Finish/ReadPixels
        // and re-upload would serialize every frame and scale with pixel count.
        gles.CopyTexSubImage2D(gles2::TEXTURE_2D, 0, 0, 0, 0, 0, width, height);
    } else if cfg!(target_os = "ios") {
        // Preserve the existing conversion path for other color encodings.
        cache.copy_storage = None;
        gles.Finish();
        let byte_count''')
    before = '''    } else {
        gles.CopyTexImage2D(gles2::TEXTURE_2D, 0, gles2::RGBA, 0, 0, width, height, 0);
    }'''
    assert part.count(before) == 1
    part = part.replace(before, before.replace('        gles.CopyTexImage2D',
        '        gles.Finish();\n        gles.CopyTexImage2D'))
    source = source[:start] + part + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
