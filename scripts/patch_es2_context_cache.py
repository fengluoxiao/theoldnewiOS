"""Own presenter GL names by EAGLContext, including shared contexts' FBOs."""


def apply(root, replace_once):
    path = root / 'src/frameworks/opengles/eagl.rs'
    replace_once(path, '    pub mapped_buffers: HashMap<GLuint, (MutPtr<GLvoid>, *mut GLvoid)>,',
        '    es2_present_cache: Rc<RefCell<Es2PresentCache>>,\n'
        '    pub mapped_buffers: HashMap<GLuint, (MutPtr<GLvoid>, *mut GLvoid)>,')
    replace_once(path, '        mapped_buffers: HashMap::new(),',
        '        es2_present_cache: Default::default(),\n        mapped_buffers: HashMap::new(),')
    replace_once(path, '''    static PRESENT_PROGRAM: std::cell::Cell<Option<PresentProgram>> =
        const { std::cell::Cell::new(None) };
    static PRESENT_OBJECTS: std::cell::Cell<Option<PresentObjects>> =
        const { std::cell::Cell::new(None) };
''', '')
    replace_once(path, 'thread_local! {\n    static IOS_PRESENT_PIXELS:', '''// GL names belong to a native context, not a host thread. Even contexts in
// one sharegroup need distinct framebuffer objects. CPU scratch bytes below
// may be reused on the thread because they contain no driver object names.
#[derive(Default)]
struct Es2PresentCache {
    program: Option<PresentProgram>,
    objects: Option<PresentObjects>,
}
impl Es2PresentCache {
    unsafe fn destroy(&mut self, gles: &mut dyn GLES) {
        if let Some(objects) = self.objects.take() {
            gles.DeleteFramebuffers(1, &objects.framebuffer);
            gles.DeleteTextures(1, &objects.texture);
            gles.DeleteBuffers(1, &objects.quad_vbo);
        }
        if let Some(program) = self.program.take() {
            gles.DeleteProgram(program.program);
        }
    }
}

thread_local! {
    static IOS_PRESENT_PIXELS:''')
    replace_once(path, 'unsafe fn ensure_present_program(gles: &mut dyn GLES) -> Option<PresentProgram> {',
        'unsafe fn ensure_present_program(gles: &mut dyn GLES, cache: &mut Es2PresentCache) -> Option<PresentProgram> {')
    replace_once(path, 'if let Some(p) = PRESENT_PROGRAM.with(|c| c.get()) {',
        'if let Some(p) = cache.program {')
    replace_once(path, '    PRESENT_PROGRAM.with(|c| c.set(Some(result)));',
        '    cache.program = Some(result);')
    replace_once(path, '    let a_pos = gles.GetAttribLocation(prog,',
        '    // Linked programs retain attached shaders until program deletion.\n'
        '    gles.DeleteShader(vs);\n    gles.DeleteShader(fs);\n\n'
        '    let a_pos = gles.GetAttribLocation(prog,')
    replace_once(path, 'unsafe fn ensure_present_objects(gles: &mut dyn GLES) -> PresentObjects {',
        'unsafe fn ensure_present_objects(gles: &mut dyn GLES, cache: &mut Es2PresentCache) -> PresentObjects {')
    replace_once(path, 'if let Some(o) = PRESENT_OBJECTS.with(|c| c.get()) {',
        'if let Some(o) = cache.objects {')
    replace_once(path, '    PRESENT_OBJECTS.with(|c| c.set(Some(result)));',
        '    cache.objects = Some(result);')
    replace_once(path, 'Caching the objects per thread and reusing',
        'Caching the objects per EAGL context and reusing')
    replace_once(path, 'unsafe fn present_renderbuffer_es2(\n    gles: &mut dyn GLES,',
        'unsafe fn present_renderbuffer_es2(\n    gles: &mut dyn GLES,\n    cache: &mut Es2PresentCache,')
    replace_once(path, 'ensure_present_objects(gles);', 'ensure_present_objects(gles, cache);')
    replace_once(path, 'ensure_present_program(gles) else {', 'ensure_present_program(gles, cache) else {')
    replace_once(path, '    let es1_present_texture = env.objc.borrow::<EAGLContextHostObject>(context)',
        '    let es2_present_cache = env.objc.borrow::<EAGLContextHostObject>(context)\n'
        '        .es2_present_cache.clone();\n'
        '    let es1_present_texture = env.objc.borrow::<EAGLContextHostObject>(context)')
    replace_once(path, '        present_renderbuffer_es2(\n            gles,',
        '        present_renderbuffer_es2(\n            gles,\n            &mut es2_present_cache.borrow_mut(),')
    replace_once(path, '- (())dealloc {\n    let host_obj =', '''- (())dealloc {
    // Delete only this context's private resources while its native context
    // is current. Shared guest textures and sibling presenter caches survive.
    if let Some(window) = env.window.as_mut() {
        let host = env.objc.borrow_mut::<EAGLContextHostObject>(this);
        if let Some(context) = host.gles_ctx.as_mut() {
            let mut gles = context.make_current(window);
            unsafe {
                host.es1_present_texture.borrow_mut().destroy(gles.as_mut());
                host.es2_present_cache.borrow_mut().destroy(gles.as_mut());
            }
        }
    }
    let host_obj =''')
