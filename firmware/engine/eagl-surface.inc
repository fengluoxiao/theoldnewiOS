/* GPL-2.0-or-later. Shared native ES metadata plus mapped EAGL drawables. */
static bool onios_surface_attach(unsigned width, unsigned height, void **out)
{
    *out = NULL;
    if (!onios_eagl_surface_ready(gles_egl_current->api)) return false;
    gles_native_save_errors(); /* Retain any preceding guest error flags. */
    void *surface = onios_eagl_surface_create(gles_egl_current->context, width, height);
    GLenum error = gles_native_driver_error();
    if (!surface || error != GL_NO_ERROR) {
        onios_eagl_surface_release(surface);
        return false;
    }
    /* GPU texels retain RGBA semantics; BGRA describes only mapped CPU bytes.
     * Keep levels readable through FBOs instead of allocating a shadow copy. */
    gles_native_level_set(GL_TEXTURE_2D, 0, GL_RGBA, width, height, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
    *out = surface;
    return true;
}
static bool gles_platform_attach_iosurface(void)
{
    return onios_surface_attach(GLES_FB_WIDTH, GLES_FB_HEIGHT, &gles_egl_current->frame_surface);
}
static void *gles_platform_frame_lock(size_t *stride)
{
    return (void *)onios_eagl_surface_lock(gles_egl_current->frame_surface, stride);
}
static void gles_platform_frame_unlock(void)
{
    onios_eagl_surface_unlock(gles_egl_current->frame_surface);
}
