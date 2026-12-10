"""Expose iOS extension entry points through the native driver and normal context sync."""


def apply(root, replace_once):
    path = root / 'src/frameworks/opengles/gles_guest.rs'
    source = path.read_text(encoding='utf-8')
    anchor = '    export_c_func!(glDrawArraysInstanced(_, _, _, _)),'
    assert source.count(anchor) == 1
    entries = '''    #[cfg(target_os = "ios")]
    export_c_func!(glDrawArraysInstancedEXT(_, _, _, _)),
    #[cfg(target_os = "ios")]
    export_c_func!(glDrawElementsInstancedEXT(_, _, _, _, _)),
    #[cfg(target_os = "ios")]
    export_c_func!(glVertexAttribDivisorEXT(_, _)),
    #[cfg(target_os = "ios")]
    export_c_func!(glTexStorage2DEXT(_, _, _, _, _)),
    #[cfg(target_os = "ios")]
    export_c_func!(glCopyTextureLevelsAPPLE(_, _, _, _)),
'''
    source = source.replace(anchor, entries + anchor)
    source += '''
// These are native OpenGL ES extension APIs, available on both ES2 and ES3
// iOS contexts. Calling the ES3-only trait defaults on an ES2 context would
// silently discard instancing/storage operations. Preserve the current EAGL
// context and translate only guest addresses, leaving execution to iOS.
#[cfg(target_os = "ios")]
mod native_extensions {
    use super::*;
    #[link(name = "OpenGLES", kind = "framework")]
    extern "C" {
        #[link_name = "glDrawArraysInstancedEXT"]
        pub fn draw_arrays(mode: GLenum, first: GLint, count: GLsizei, instances: GLsizei);
        #[link_name = "glDrawElementsInstancedEXT"]
        pub fn draw_elements(mode: GLenum, count: GLsizei, kind: GLenum, indices: *const GLvoid, instances: GLsizei);
        #[link_name = "glVertexAttribDivisorEXT"]
        pub fn divisor(index: GLuint, divisor: GLuint);
        #[link_name = "glTexStorage2DEXT"]
        pub fn texture_storage(target: GLenum, levels: GLsizei, format: GLenum, width: GLsizei, height: GLsizei);
        #[link_name = "glCopyTextureLevelsAPPLE"]
        pub fn copy_levels(destination: GLuint, source: GLuint, base: GLint, count: GLsizei);
    }
}
#[cfg(target_os = "ios")]
fn glDrawArraysInstancedEXT(env: &mut Environment, mode: GLenum, first: GLint, count: GLsizei, instances: GLsizei) {
    with_ctx_and_mem(env, |_gles, _mem| unsafe { native_extensions::draw_arrays(mode, first, count, instances) });
}
#[cfg(target_os = "ios")]
fn glDrawElementsInstancedEXT(env: &mut Environment, mode: GLenum, count: GLsizei, kind: GLenum, indices: ConstVoidPtr, instances: GLsizei) {
    with_ctx_and_mem(env, |gles, mem| unsafe {
        let mut buffer = 0;
        gles.GetIntegerv(ELEMENT_ARRAY_BUFFER_BINDING, &mut buffer);
        // An EBO value is a byte offset, not a guest memory pointer. Validate
        // positive client-array ranges only; invalid counts/types go to GL.
        let width = match kind { gles11::UNSIGNED_BYTE => Some(1u32), gles11::UNSIGNED_SHORT => Some(2), 0x1405 /* GL_UNSIGNED_INT (ES3/OES_element_index_uint) */ => Some(4), _ => None };
        let pointer = if buffer != 0 || count <= 0 || instances <= 0 || width.is_none() {
            indices.to_bits() as usize as *const GLvoid
        } else {
            let bytes = (count as u32).checked_mul(width.unwrap()).expect("client index range exceeds ARM32");
            mem.bytes_at(indices.cast(), bytes).as_ptr().cast()
        };
        native_extensions::draw_elements(mode, count, kind, pointer, instances);
    });
}
#[cfg(target_os = "ios")]
fn glVertexAttribDivisorEXT(env: &mut Environment, index: GLuint, divisor: GLuint) {
    with_ctx_and_mem(env, |_gles, _mem| unsafe { native_extensions::divisor(index, divisor) });
}
#[cfg(target_os = "ios")]
fn glTexStorage2DEXT(env: &mut Environment, target: GLenum, levels: GLsizei, format: GLenum, width: GLsizei, height: GLsizei) {
    with_ctx_and_mem(env, |_gles, _mem| unsafe { native_extensions::texture_storage(target, levels, format, width, height) });
}
#[cfg(target_os = "ios")]
fn glCopyTextureLevelsAPPLE(env: &mut Environment, destination: GLuint, source: GLuint, base: GLint, count: GLsizei) {
    with_ctx_and_mem(env, |_gles, _mem| unsafe { native_extensions::copy_levels(destination, source, base, count) });
}
'''
    path.write_text(source, encoding='utf-8', newline='\n')
