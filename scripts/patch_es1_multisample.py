"""Bridge Apple's ES1 multisample allocation and resolve to native iOS GL."""


def apply(root, replace_once):
    replace_once(root / 'src/gles/gl_bindings/build.rs',
        '            "GL_OES_point_size_array",',
        '            "GL_OES_point_size_array",\n            "GL_APPLE_framebuffer_multisample",')
    replace_once(root / 'src/gles/gles1_native.rs',
        "impl GLES for GLES1Native<'_> {", '''impl GLES for GLES1Native<'_> {
    // Native iOS ES1 exposes the same APPLE multisample extension as ES2.
    // A single-sample allocation plus a no-op resolve leaves the separate
    // drawable renderbuffer empty, even though the app's draws succeeded.
    unsafe fn RenderbufferStorageMultisampleAPPLE(&mut self, target: GLenum,
        samples: GLsizei, internalformat: GLenum, width: GLsizei, height: GLsizei) {
        if gles11::RenderbufferStorageMultisampleAPPLE::is_loaded() {
            gles11::RenderbufferStorageMultisampleAPPLE(target, samples, internalformat, width, height);
        } else {
            self.pending_synthetic_error.set(gles11::INVALID_OPERATION);
        }
    }
    unsafe fn ResolveMultisampleFramebufferAPPLE(&mut self) {
        if gles11::ResolveMultisampleFramebufferAPPLE::is_loaded() {
            gles11::ResolveMultisampleFramebufferAPPLE();
        } else {
            self.pending_synthetic_error.set(gles11::INVALID_OPERATION);
        }
    }
''')
