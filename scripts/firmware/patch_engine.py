"""Auditable iOS API adjustments to the pinned upstream renderer; no guest patches."""
from pathlib import Path
import json


def replace(text, old, new, count=1):
    if text.count(old) != count:
        raise RuntimeError('Pinned renderer patch no longer matches: ' + old[:100])
    return text.replace(old, new)


def patch_renderer(source, root):
    path = Path(source) / 'hw/arm/gles-host.c'
    text = path.read_text(encoding='utf-8')
    text = replace(text, '#include <OpenGLES/ES1/glext.h>', '''#include <OpenGLES/ES1/glext.h>
/* Shared wire validation also names ES2/3 tokens. Declarations are not a
 * claim that an ES1 context supports the corresponding capabilities. */
#include <OpenGLES/ES3/gl.h>
static inline void onios_gl_clip_plane(GLenum plane, const double *equation)
{
    GLfloat values[4];
    for (unsigned i = 0; i < 4; i++) values[i] = equation[i];
    glClipPlanef(plane, values);
}
#define glClipPlane onios_gl_clip_plane
#ifndef GL_UNSIGNED_INT_8_8_8_8
#define GL_UNSIGNED_INT_8_8_8_8 0x8035
#define GL_UNSIGNED_INT_8_8_8_8_REV 0x8367
#endif''')
    text = replace(text, '#include "powervr/pvrtc.h"', '#include "powervr/pvrtc.h"\n#include "onios-unpack.h"')
    # ES1 has no core unpack row-length control. Upload bounded packed rows
    # instead; desktop and ANGLE retain their native pixel-store path.
    text = replace(text, '    glPixelStorei(GL_UNPACK_ROW_LENGTH, 0);', '''#if !defined(GLES_HOST_EAGL) || defined(GLES_HOST_ANGLE)
    glPixelStorei(GL_UNPACK_ROW_LENGTH, 0);
#endif''', count=4)
    text = replace(text, '    glPixelStorei(GL_UNPACK_ROW_LENGTH, u->row_length);', '''#if !defined(GLES_HOST_EAGL) || defined(GLES_HOST_ANGLE)
    glPixelStorei(GL_UNPACK_ROW_LENGTH, u->row_length);
#endif''')
    marker = 'static size_t gles_image_bytes(uint32_t w, uint32_t h, size_t bpp,\n                               size_t align)\n{'
    helper = '''static bool onios_unpack_pixels(GLESUnpack *u, uint32_t w, uint32_t h,
    size_t bpp, const uint8_t **pixels, void **owned)
{
#if defined(GLES_HOST_EAGL) && !defined(GLES_HOST_ANGLE)
    if (u->row_length && *pixels && w && h) {
        size_t row = (size_t)w * bpp;
        if (row > GLES_MAX_TEX_BYTES || h > GLES_MAX_TEX_BYTES / row) return false;
        size_t bytes = row * h;
        *owned = g_malloc(bytes);
        if (!onios_tighten_rows(*pixels, u->bytes, *owned, bytes, w, h, bpp,
                               (size_t)u->row_length * bpp)) return false;
        *pixels = *owned;
        u->bytes = bytes;
        u->row_length = 0;
        u->alignment = 1;
    }
#endif
    return true;
}

'''
    text = replace(text, marker, helper + marker)
    text = replace(text, '        gles_unpack_apply(&unpack);', '''        g_autofree void *host_pixels = NULL;
        if (!onios_unpack_pixels(&unpack, w, h, bpp, &px, &host_pixels))
            return gles_reject(GL_INVALID_VALUE);
        n = unpack.bytes;
        gles_unpack_apply(&unpack);''', count=2)
    path.write_text(text, encoding='utf-8')
    (Path(source)/'hw/arm/onios-unpack.h').write_text((Path(root)/'firmware/engine/unpack.h').read_text(encoding='utf-8'))


def patch_initialization(source, root):
    path = Path(source)/'meson.build'
    text = path.read_text(encoding='utf-8')
    # Target-only project arguments leave compiler feature probes, native build
    # generators and separately built dependency archives intact.
    marker = "have_rust = add_languages('rust', native: false,"
    text = replace(text, marker, "add_project_arguments('-Dexit=onios_engine_exit', language: all_languages, native: false)\n" + marker)
    path.write_text(text, encoding='utf-8')
    path = Path(source)/'contrib/ios-app/qemu-ios-entry.c'
    text = path.read_text(encoding='utf-8')
    # Match the upstream embedded iPod boot contract (BootRecipe.iPod),
    # independent of firmware version. Its TV-out shutdown handshakes are
    # incomplete without this existing device-model compatibility option.
    # This is not a complete TV-out implementation; leave that limitation clear.
    text = replace(text, '    qemu_init(argc, argv);', '''    g_setenv("IT_TVOUT_READY", "1", TRUE);
    fprintf(stderr, "[FIRMWARE-BOOT-CONTRACT] tvout-ready=1 model=upstream-compat\\n");
    qemu_init(argc, argv);''')
    text = replace(text, '    qemu_init(argc, argv);', '    qemu_init(argc, argv);\n    onios_init_complete();')
    text = replace(text, 'int qemu_ios_main(int argc, char **argv);', 'void onios_init_complete(void);\nint qemu_ios_main(int argc, char **argv);')
    text = replace(text, 'void onios_init_complete(void);', '''void onios_init_complete(void);
void onios_progress_start(void);
void onios_progress_stop(void);''')
    text = replace(text, '    qemu_ios_ui_vm_started();', '    qemu_ios_ui_vm_started();\n    onios_progress_start();')
    text = replace(text, '    qemu_ios_ui_vm_stopped();', '    onios_progress_stop();\n    qemu_ios_ui_vm_stopped();')
    path.write_text(text, encoding='utf-8')
    # qemu_init_subsystems performs QOM registration under the engine lock.
    # Check the shared device classes only after that existing call; do not
    # initialize modules twice or instantiate devices outside machine setup.
    devices = json.loads((Path(root)/'firmware/engine/devices.json').read_text(encoding='utf-8'))
    names = ',\n            '.join(json.dumps(device['type']) for device in devices['shared'] if 'type' in device)
    check = '''
    {
        static const char *const required_types[] = {
            %s
        };
        unsigned missing = 0;
        for (size_t i = 0; i < G_N_ELEMENTS(required_types); i++) {
            if (!object_class_by_name(required_types[i])) {
                fprintf(stderr, "[FIRMWARE-DEVICE-MISSING] %%s\\n", required_types[i]);
                missing++;
            }
        }
        fprintf(stderr, "[FIRMWARE-DEVICES] required=%%zu missing=%%u\\n",
                G_N_ELEMENTS(required_types), missing);
        if (missing) {
            exit(EXIT_FAILURE);
        }
    }
''' % names
    path = Path(source)/'system/vl.c'
    text = path.read_text(encoding='utf-8')
    text = replace(text, '    qemu_init_subsystems();', '    qemu_init_subsystems();\n' + check)
    path.write_text(text, encoding='utf-8')
    path = Path(source)/'hw/arm/ipod_touch_timer.c'
    text = path.read_text(encoding='utf-8')
    text = replace(text, '#include "qemu/main-loop.h"', '#include "qemu/main-loop.h"\nvoid onios_timer_event(unsigned event);')
    text = replace(text, '        qemu_irq_raise(s->irq);', '        onios_timer_event(1);\n        qemu_irq_raise(s->irq);')
    text = replace(text, '    if (addr == s->irqlatch) {\n        qemu_irq_lower(s->irq);',
                   '    if (addr == s->irqlatch) {\n        onios_timer_event(2);\n        qemu_irq_lower(s->irq);')
    text = replace(text, '            if (value & TIMER_STATE_START) {',
                   '            if (value & TIMER_STATE_START) {\n                onios_timer_event(3);')
    path.write_text(text, encoding='utf-8')
