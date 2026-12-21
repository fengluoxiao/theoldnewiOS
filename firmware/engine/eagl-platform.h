/* SPDX-License-Identifier: GPL-2.0-or-later
 * EAGL lifetime/symbol adapter. EGL spellings serve only the shared fence
 * leaf; no EGL runtime, display, surface or Android GL driver is linked.
 */
#ifndef ONIOS_EAGL_PLATFORM_H
#define ONIOS_EAGL_PLATFORM_H
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
/* Apple publishes core declarations rather than Khronos PFN typedefs.
 * Derive the exact ABI from the SDK; this does not enable an ES3 context. */
typedef __typeof__(glBlitFramebuffer) *PFNGLBLITFRAMEBUFFERPROC;
typedef __typeof__(glRenderbufferStorageMultisample) *PFNGLRENDERBUFFERSTORAGEMULTISAMPLEPROC;
bool onios_eagl_create(unsigned api, void *share, void **output);
int onios_eagl_set_current(void *context);
void onios_eagl_release(void *context);
void *onios_eagl_get_proc(const char *name);
/* Core ES1/ES2 checks return 0 on success, nonzero on failure. IOSurface
 * availability is reported separately; unsupported mapping uses readback. */
int onios_eagl_selftest(void);
void *onios_eagl_surface_create(void *context, unsigned width, unsigned height);
void onios_eagl_surface_release(void *surface);
const void *onios_eagl_surface_lock(void *surface, size_t *stride);
void onios_eagl_surface_unlock(void *surface);
bool onios_eagl_surface_ready(unsigned api);
void onios_thread_role(const char *role);
typedef void *EGLContext;
typedef void *EGLDisplay;
typedef void *EGLSyncKHR;
typedef unsigned EGLenum;
typedef int EGLint;
typedef unsigned EGLBoolean;
typedef uint64_t EGLTimeKHR;
typedef EGLSyncKHR (*PFNEGLCREATESYNCKHRPROC)(EGLDisplay, EGLenum, const EGLint *);
typedef EGLint (*PFNEGLCLIENTWAITSYNCKHRPROC)(EGLDisplay, EGLSyncKHR, EGLint, EGLTimeKHR);
typedef EGLBoolean (*PFNEGLDESTROYSYNCKHRPROC)(EGLDisplay, EGLSyncKHR);
#define EGL_NO_DISPLAY ((EGLDisplay)0)
#define EGL_NO_SYNC_KHR ((EGLSyncKHR)0)
#define EGL_SYNC_FENCE_KHR 0x30F9
#define EGL_SYNC_FLUSH_COMMANDS_BIT_KHR 1
#define EGL_TIMEOUT_EXPIRED_KHR 0x30F5
#define EGL_CONDITION_SATISFIED_KHR 0x30F6
#define EGL_FOREVER_KHR UINT64_MAX
#define eglGetProcAddress onios_eagl_get_proc
#endif
