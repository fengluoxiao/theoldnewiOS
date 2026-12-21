/* SPDX-License-Identifier: GPL-2.0-or-later
 * EAGL adapter for Chestnut's shared native ES1/ES2 renderer. No guest code.
 */
#include "qemu/osdep.h"
#include <objc/message.h>
#include <objc/runtime.h>
#include <OpenGLES/ES1/gl.h>
#include <OpenGLES/ES1/glext.h>
#include <OpenGLES/ES3/gl.h>
#include <OpenGLES/ES3/glext.h>
#include <dlfcn.h>
#include <CoreFoundation/CoreFoundation.h>
#include <IOSurface/IOSurfaceRef.h>
#include "eagl-platform.h"
#ifndef GL_BGRA_EXT
#define GL_BGRA_EXT 0x80E1
#endif

typedef struct { id object; unsigned api; } OnEAGL;
static __thread OnEAGL *eagl_current;
static unsigned mapped_api_mask;

static void surface_int(CFMutableDictionaryRef d, CFStringRef key, int value)
{
    CFNumberRef number = CFNumberCreate(NULL, kCFNumberIntType, &value);
    if (number) { CFDictionarySetValue(d, key, number); CFRelease(number); }
}
void *onios_eagl_surface_create(void *opaque, unsigned width, unsigned height)
{
    OnEAGL *context = opaque;
    if (!context || context != eagl_current || !width || !height || width > 2048 || height > 2048)
        return NULL;
    SEL selector = sel_registerName("texImageIOSurface:target:internalFormat:width:height:format:type:plane:");
    if (!((BOOL (*)(id, SEL, SEL))objc_msgSend)(context->object,
        sel_registerName("respondsToSelector:"), selector)) return NULL;
    CFMutableDictionaryRef d = CFDictionaryCreateMutable(NULL, 0,
        &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    if (!d) return NULL;
    surface_int(d, kIOSurfaceWidth, width); surface_int(d, kIOSurfaceHeight, height);
    surface_int(d, kIOSurfaceBytesPerElement, 4); surface_int(d, kIOSurfacePixelFormat, 0x42475241);
    IOSurfaceRef surface = IOSurfaceCreate(d); CFRelease(d);
    if (!surface) return NULL;
    /* Exact EAGLIOSurface ABI, shared by ES1 and ES2. */
    typedef BOOL (*Bind)(id, SEL, IOSurfaceRef, unsigned long, unsigned long,
                         uint32_t, uint32_t, unsigned long, unsigned long, uint32_t);
    if (!((Bind)objc_msgSend)(context->object, selector, surface, GL_TEXTURE_2D,
        GL_RGBA, width, height, GL_BGRA_EXT, GL_UNSIGNED_BYTE, 0)) {
        CFRelease(surface); return NULL;
    }
    return surface;
}
void onios_eagl_surface_release(void *surface) { if (surface) CFRelease(surface); }
const void *onios_eagl_surface_lock(void *opaque, size_t *stride)
{
    IOSurfaceRef surface = opaque;
    if (!surface || IOSurfaceLock(surface, kIOSurfaceLockReadOnly, NULL)) return NULL;
    const void *bytes = IOSurfaceGetBaseAddress(surface);
    if (!bytes) { IOSurfaceUnlock(surface, kIOSurfaceLockReadOnly, NULL); return NULL; }
    *stride = IOSurfaceGetBytesPerRow(surface);
    return bytes;
}
void onios_eagl_surface_unlock(void *surface)
{
    if (surface) IOSurfaceUnlock(surface, kIOSurfaceLockReadOnly, NULL);
}
bool onios_eagl_surface_ready(unsigned api) { return api <= 2 && (mapped_api_mask & (1u << api)); }
int onios_eagl_set_current(void *opaque)
{
    OnEAGL *context = opaque;
    if (context == eagl_current) return 0;
    Class cls = objc_getClass("EAGLContext");
    if (!cls || !((BOOL (*)(id, SEL, id))objc_msgSend)((id)cls,
        sel_registerName("setCurrentContext:"), context ? context->object : nil)) return -1;
    eagl_current = context;
    return 0;
}
bool onios_eagl_create(unsigned api, void *share, void **output)
{
    *output = NULL;
    /* The wire executor supports ES1/ES2; API3 must not be downgraded. */
    if (api != 1 && api != 2) return false;
    OnEAGL *parent = share;
    if (parent && parent->api != api) return false;
    Class cls = objc_getClass("EAGLContext");
    if (!cls) return false;
    id object = ((id (*)(id, SEL))objc_msgSend)((id)cls, sel_registerName("alloc"));
    if (parent) {
        id group = ((id (*)(id, SEL))objc_msgSend)(parent->object, sel_registerName("sharegroup"));
        object = ((id (*)(id, SEL, unsigned long, id))objc_msgSend)(object,
            sel_registerName("initWithAPI:sharegroup:"), api, group);
    } else {
        object = ((id (*)(id, SEL, unsigned long))objc_msgSend)(object, sel_registerName("initWithAPI:"), api);
    }
    if (!object) return false;
    OnEAGL *context = g_new0(OnEAGL, 1);
    context->object = object; context->api = api;
    *output = context; /* Binding belongs to the shared CGL wrapper. */
    return true;
}
void onios_eagl_release(void *opaque)
{
    OnEAGL *context = opaque;
    if (!context) return;
    if (eagl_current == context && onios_eagl_set_current(NULL)) {
        fprintf(stderr, "[FIRMWARE-GRAPHICS] EAGL unbind failed; retaining current context\n");
        return;
    }
    ((void (*)(id, SEL))objc_msgSend)(context->object, sel_registerName("release"));
    g_free(context);
}
static bool has_extension(const char *list, const char *name)
{
    size_t n = strlen(name);
    for (const char *p = list; p && (p = strstr(p, name)); p += n)
        if ((p == list || p[-1] == ' ') && (!p[n] || p[n] == ' ')) return true;
    return false;
}
/* APPLE_sync has the core sync ABI/tokens but is an ES2 extension. Resolve
 * its actual entries only after checking that extension on this context.
 * ES3 headers omit these extension spellings after promotion to core. */
static __typeof__(glFenceSync) *apple_fence;
static __typeof__(glClientWaitSync) *apple_wait;
static __typeof__(glDeleteSync) *apple_delete;
static EGLSyncKHR native_fence(EGLDisplay d, EGLenum type, const EGLint *attrs)
{
    if (type != EGL_SYNC_FENCE_KHR || (attrs && attrs[0] != 0x3038)) return NULL;
    return (void *)apple_fence(GL_SYNC_GPU_COMMANDS_COMPLETE, 0);
}
static EGLint native_wait(EGLDisplay d, EGLSyncKHR sync, EGLint flags, EGLTimeKHR timeout)
{
    GLenum result = apple_wait((GLsync)sync,
        flags & EGL_SYNC_FLUSH_COMMANDS_BIT_KHR ? GL_SYNC_FLUSH_COMMANDS_BIT : 0, timeout);
    if (result == GL_TIMEOUT_EXPIRED) return EGL_TIMEOUT_EXPIRED_KHR;
    if (result == GL_ALREADY_SIGNALED || result == GL_CONDITION_SATISFIED)
        return EGL_CONDITION_SATISFIED_KHR;
    return 0;
}
static EGLBoolean native_destroy(EGLDisplay d, EGLSyncKHR sync)
{
    apple_delete((GLsync)sync);
    return 1;
}
void *onios_eagl_get_proc(const char *name)
{
    if (!strncmp(name, "egl", 3)) {
        if (!eagl_current || !has_extension((const char *)glGetString(GL_EXTENSIONS), "GL_APPLE_sync"))
            return NULL; /* Shared fence leaf falls back to real glFinish. */
        if (!apple_fence) {
            apple_fence = dlsym(RTLD_DEFAULT, "glFenceSyncAPPLE");
            apple_wait = dlsym(RTLD_DEFAULT, "glClientWaitSyncAPPLE");
            apple_delete = dlsym(RTLD_DEFAULT, "glDeleteSyncAPPLE");
        }
        if (!apple_fence || !apple_wait || !apple_delete) return NULL;
        if (!strcmp(name, "eglCreateSyncKHR")) return (void *)native_fence;
        if (!strcmp(name, "eglClientWaitSyncKHR")) return (void *)native_wait;
        if (!strcmp(name, "eglDestroySyncKHR")) return (void *)native_destroy;
        return NULL;
    }
    return dlsym(RTLD_DEFAULT, name);
}
static GLuint test_shader(GLenum kind, const char *source)
{
    GLuint shader = glCreateShader(kind);
    glShaderSource(shader, 1, &source, NULL); glCompileShader(shader);
    GLint ok = 0; glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[1024] = {0}; glGetShaderInfoLog(shader, sizeof(log), NULL, log);
        fprintf(stderr, "[FIRMWARE-GRAPHICS] shader-test %s\n", log);
        glDeleteShader(shader); return 0;
    }
    return shader;
}
/* Native oracle on first guest graphics use (same guarded graphics thread).
 * Separate test sharegroups: no guest state, framebuffer or image is faked.
 */
static bool native_test(unsigned api)
{
    void *first = NULL, *second = NULL, *separate = NULL;
    GLuint texture = 0, output = 0, fbo = 0, buffer = 0, program = 0;
    bool shared = false, isolated = false, state = false, pixels = false, shaders = api == 1;
    if (!onios_eagl_create(api, NULL, &first) || onios_eagl_set_current(first)) goto done;
    fprintf(stderr, "[FIRMWARE-GRAPHICS] native-api=%u renderer=%s version=%s\n",
            api, glGetString(GL_RENDERER), glGetString(GL_VERSION));
    const uint8_t red[] = {255, 0, 0, 255};
    glGenTextures(1, &texture); glBindTexture(GL_TEXTURE_2D, texture);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, red);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    glViewport(3, 4, 7, 8);
    if (api == 1) { glMatrixMode(GL_MODELVIEW); glLoadIdentity(); glTranslatef(3, 4, 0); }
    if (api == 2) {
        GLuint vertex = test_shader(GL_VERTEX_SHADER, "attribute vec2 p; void main(){gl_Position=vec4(p,0.,1.);}");
        GLuint fragment = test_shader(GL_FRAGMENT_SHADER,
            "precision mediump float; uniform sampler2D tex; void main(){gl_FragColor=texture2D(tex,vec2(.5));}");
        if (!vertex || !fragment) goto done;
        program = glCreateProgram(); glAttachShader(program, vertex); glAttachShader(program, fragment);
        glBindAttribLocation(program, 0, "p"); glLinkProgram(program);
        GLint linked = 0; glGetProgramiv(program, GL_LINK_STATUS, &linked);
        shaders = linked; if (!linked) goto done;
        const GLfloat triangle[] = {-1, -1, 3, -1, -1, 3};
        glGenBuffers(1, &buffer); glBindBuffer(GL_ARRAY_BUFFER, buffer);
        glBufferData(GL_ARRAY_BUFFER, sizeof(triangle), triangle, GL_STATIC_DRAW);
    }
    glFinish();
    if (!onios_eagl_create(api, first, &second) || onios_eagl_set_current(second)) goto done;
    shared = glIsTexture(texture);
    if (api == 2) shared = shared && glIsBuffer(buffer) && glIsProgram(program);
    if (api == 1) {
        GLfloat matrix[16]; glGetFloatv(GL_MODELVIEW_MATRIX, matrix);
        state = matrix[12] == 0 && matrix[13] == 0;
        glGenFramebuffersOES(1, &fbo); glBindFramebufferOES(GL_FRAMEBUFFER_OES, fbo);
        glFramebufferTexture2DOES(GL_FRAMEBUFFER_OES, GL_COLOR_ATTACHMENT0_OES, GL_TEXTURE_2D, texture, 0);
        if (glCheckFramebufferStatusOES(GL_FRAMEBUFFER_OES) == GL_FRAMEBUFFER_COMPLETE_OES) {
            uint8_t result[4] = {0}; glReadPixels(0, 0, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, result);
            pixels = !memcmp(red, result, sizeof(red));
        }
    } else {
        GLint binding = -1; glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &binding); state = binding == 0;
        glGenTextures(1, &output); glBindTexture(GL_TEXTURE_2D, output);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, 1, 1, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
        glGenFramebuffers(1, &fbo); glBindFramebuffer(GL_FRAMEBUFFER, fbo);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, output, 0);
        if (glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE) {
            glUseProgram(program); glUniform1i(glGetUniformLocation(program, "tex"), 0);
            glActiveTexture(GL_TEXTURE0); glBindTexture(GL_TEXTURE_2D, texture);
            glBindBuffer(GL_ARRAY_BUFFER, buffer); glEnableVertexAttribArray(0);
            glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, NULL);
            glViewport(0, 0, 1, 1); glDrawArrays(GL_TRIANGLES, 0, 3);
            uint8_t result[4] = {0}; glReadPixels(0, 0, 1, 1, GL_RGBA, GL_UNSIGNED_BYTE, result);
            pixels = !memcmp(red, result, sizeof(red)) && glGetError() == GL_NO_ERROR;
        }
    }
    if (!onios_eagl_create(api, NULL, &separate) || onios_eagl_set_current(separate)) goto done;
    isolated = !glIsTexture(texture);
    if (api == 2) isolated = isolated && !glIsBuffer(buffer) && !glIsProgram(program);
    if (onios_eagl_set_current(first) == 0) {
        GLint v[4]; glGetIntegerv(GL_VIEWPORT, v);
        state = state && v[0] == 3 && v[1] == 4 && v[2] == 7 && v[3] == 8;
        if (api == 1) {
            GLfloat m[16]; glGetFloatv(GL_MODELVIEW_MATRIX, m);
            state = state && m[12] == 3 && m[13] == 4;
        }
    } else state = false;
done:
    /* Releasing every native sharegroup reclaims all objects on partial
     * construction too; no test binding remains for the guest wrapper. */
    onios_eagl_set_current(NULL);
    onios_eagl_release(separate); onios_eagl_release(second); onios_eagl_release(first);
    bool passed = shared && isolated && state && pixels && shaders;
    fprintf(stderr, "[FIRMWARE-GRAPHICS] native-es%u shared=%d isolated=%d state=%d pixels=%d shaders=%d result=%s\n",
            api, shared, isolated, state, pixels, shaders, passed ? "pass" : "fail");
    return passed;
}
static bool native_surface_test(unsigned api)
{
    void *context = NULL, *surface = NULL;
    GLuint texture = 0, fbo = 0;
    bool ok = false;
    if (!onios_eagl_create(api, NULL, &context) || onios_eagl_set_current(context)) goto done;
    glGenTextures(1, &texture); glBindTexture(GL_TEXTURE_2D, texture);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    if (api == 1) { glGenFramebuffersOES(1, &fbo); glBindFramebufferOES(GL_FRAMEBUFFER_OES, fbo); }
    else { glGenFramebuffers(1, &fbo); glBindFramebuffer(GL_FRAMEBUFFER, fbo); }
    for (unsigned step = 0; step < 2; step++) {
        unsigned w = step ? 13 : 8, h = step ? 7 : 8;
        void *next = onios_eagl_surface_create(context, w, h);
        if (!next) goto done;
        onios_eagl_surface_release(surface); surface = next;
        if (api == 1) glFramebufferTexture2DOES(GL_FRAMEBUFFER_OES, GL_COLOR_ATTACHMENT0_OES, GL_TEXTURE_2D, texture, 0);
        else glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture, 0);
        GLenum status = api == 1 ? glCheckFramebufferStatusOES(GL_FRAMEBUFFER_OES) : glCheckFramebufferStatus(GL_FRAMEBUFFER);
        if (status != GL_FRAMEBUFFER_COMPLETE) goto done;
        glViewport(0, 0, w, h); glDisable(GL_SCISSOR_TEST);
        glClearColor(0, 0, 1, 1); glClear(GL_COLOR_BUFFER_BIT);
        glEnable(GL_SCISSOR_TEST); glScissor(0, 0, 1, 1);
        glClearColor(1, 0, 0, 1); glClear(GL_COLOR_BUFFER_BIT); glDisable(GL_SCISSOR_TEST);
        glFlush(); /* Lock is the real producer/consumer wait, no AvoidSync. */
        size_t stride = 0;
        const uint8_t *p = onios_eagl_surface_lock(surface, &stride);
        if (!p) goto done;
        if (stride < w*4) { onios_eagl_surface_unlock(surface); goto done; }
        const uint8_t *last = p + (h-1) * stride + (w-1) * 4;
        bool pixels = stride >= w*4 && p[0] == 0 && p[1] == 0 && p[2] == 255 && p[3] == 255 &&
            last[0] == 255 && last[1] == 0 && last[2] == 0 && last[3] == 255;
        onios_eagl_surface_unlock(surface);
        if (!pixels || glGetError() != GL_NO_ERROR) goto done;
    }
    ok = true;
done:
    onios_eagl_set_current(NULL); onios_eagl_release(context); onios_eagl_surface_release(surface);
    if (ok) mapped_api_mask |= 1u << api;
    fprintf(stderr, "[FIRMWARE-GRAPHICS] native-es%u IOSurface BGRA/origin/stride/resize result=%s\n",
            api, ok ? "pass" : "fallback-readback");
    return ok;
}
int onios_eagl_selftest(void)
{
    bool es1 = native_test(1), es2 = native_test(2);
    native_surface_test(1); native_surface_test(2);
    return es1 && es2 ? 0 : -1;
}
