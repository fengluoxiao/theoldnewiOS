"""Keep ES3 driver strings in their own EAGL context instead of the ES2 cache."""


def apply(root, replace_once):
    path = root / 'src/frameworks/opengles/eagl.rs'
    replace_once(path, 'use crate::mem::MutPtr;', 'use crate::mem::{ConstPtr, MutPtr};')
    replace_once(path, '    pub(super) api: EAGLRenderingAPI,', '''    pub(super) api: EAGLRenderingAPI,
    pub(super) native_strings: HashMap<(GLenum, Option<GLuint>), ConstPtr<u8>>,''')
    replace_once(path, '        api: kEAGLRenderingAPIOpenGLES1,', '''        api: kEAGLRenderingAPIOpenGLES1,
        native_strings: HashMap::new(),''')
    path = root / 'src/frameworks/opengles/gles_guest.rs'
    replace_once(path, 'fn glGetString(env: &mut Environment, name: GLenum) -> ConstPtr<GLubyte> {', '''fn glGetString(env: &mut Environment, name: GLenum) -> ConstPtr<GLubyte> {
    let context = *env.framework_state.opengles.current_ctx_for_thread(env.current_thread);
    if let Some(context) = context {
        if env.objc.borrow::<EAGLContextHostObject>(context).api == 3 {
            return native_context_string(env, context, name, None);
        }
    }''')
    source = path.read_text(encoding='utf-8')
    start = source.index('fn glGetStringi(')
    end = source.index('\n}', start) + 2
    source = source[:start] + '''fn glGetStringi(env: &mut Environment, name: GLenum, index: GLuint) -> ConstPtr<u8> {
    let context = *env.framework_state.opengles.current_ctx_for_thread(env.current_thread);
    match context {
        Some(context) => native_context_string(env, context, name, Some(index)),
        None => ConstPtr::null(),
    }
}''' + source[end:]
    source += '''
// The ES3 backend also answers is_es2(), which describes its shader-based
// interface rather than the EAGL API version. The historical boolean-keyed
// cache must not make an API3 context claim ES2/GLSL1.00 capabilities. Keep
// native version/extensions (including indexed queries) stable per context.
fn native_context_string(env: &mut Environment, context: crate::objc::id,
                         name: GLenum, index: Option<GLuint>) -> ConstPtr<u8> {
    let key = (name, index);
    if let Some(&pointer) = env.objc.borrow::<EAGLContextHostObject>(context).native_strings.get(&key) {
        return pointer;
    }
    let bytes = with_ctx_and_mem(env, |gles, _mem| unsafe {
        let pointer = match index {
            Some(index) => gles.GetStringi(name, index),
            None => gles.GetString(name),
        };
        if pointer.is_null() { None }
        else { Some(std::ffi::CStr::from_ptr(pointer.cast()).to_bytes().to_vec()) }
    });
    // Keep invalid-enum/index errors visible to the guest and never cache a
    // failed query as a fabricated string.
    let Some(bytes) = bytes else { return ConstPtr::null(); };
    let pointer = env.mem.alloc_and_write_cstr(&bytes).cast_const();
    env.objc.borrow_mut::<EAGLContextHostObject>(context).native_strings.insert(key, pointer);
    pointer
}
'''
    path.write_text(source, encoding='utf-8', newline='\n')
