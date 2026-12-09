"""Reuse per-context ES1 storage and keep native iOS copies on the GPU."""


def apply(root, replace_once):
    path = root / 'src/frameworks/opengles/eagl.rs'
    replace_once(path, '    pub mapped_buffers: HashMap<GLuint, (MutPtr<GLvoid>, *mut GLvoid)>,',
        '    es1_present_texture: Rc<RefCell<oldnewios_readback::Es1PresentTexture>>,\n'
        '    pub mapped_buffers: HashMap<GLuint, (MutPtr<GLvoid>, *mut GLvoid)>,')
    replace_once(path, '        mapped_buffers: HashMap::new(),',
        '        es1_present_texture: Default::default(),\n        mapped_buffers: HashMap::new(),')
    source = path.read_text(encoding='utf-8')
    start = source.index('unsafe fn present_renderbuffer(env:')
    fragment = source[start:]
    before = '    let Some(gles_ctx) = super::get_thread_context('
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, '''    let es1_present_texture = env.objc.borrow::<EAGLContextHostObject>(context)
        .es1_present_texture.clone();
''' + before)
    before = '''    let mut texture: GLuint = 0;
    gles.GenTextures(1, &mut texture);
    gles.BindTexture(gles11::TEXTURE_2D, texture);'''
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, '''    let texture = if cfg!(target_os = "ios") {
        es1_present_texture.borrow_mut().bind(gles, width, height)
    } else {
        let mut texture = 0;
        gles.GenTextures(1, &mut texture);
        gles.BindTexture(gles11::TEXTURE_2D, texture);
        texture
    };''')
    before = '''    gles.Finish();
    gles.CopyTexImage2D(
        gles11::TEXTURE_2D,
        0,
        gles11::RGB as _,
        0,
        0,
        width,
        height,
        0,
    );'''
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, '''    // Copy commands are ordered after preceding draws in the same iOS GL
    // context. No CPU wait or storage reallocation is needed for this copy.
    if cfg!(target_os = "ios") {
        gles.CopyTexSubImage2D(gles11::TEXTURE_2D, 0, 0, 0, 0, 0, width, height);
    } else {
        gles.Finish();
        gles.CopyTexImage2D(gles11::TEXTURE_2D, 0, gles11::RGB as _, 0, 0, width, height, 0);
    }''')
    before = '    gles.DeleteTextures(1, &texture);'
    assert fragment.count(before) == 1
    fragment = fragment.replace(before, '''    // On iOS the context owns the private texture until context destruction.
    if !cfg!(target_os = "ios") { gles.DeleteTextures(1, &texture); }''')
    fragment = fragment.replace('after Finish + CopyTexImage2D', 'after ordered CopyTexSubImage2D')
    fragment = fragment.replace('after DeleteTextures', 'after cached texture presentation')
    source = source[:start] + fragment
    path.write_text(source, encoding='utf-8', newline='\n')
