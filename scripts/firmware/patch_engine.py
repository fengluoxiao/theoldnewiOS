"""Auditable iOS API adjustments to the pinned upstream renderer; no guest patches."""
from pathlib import Path
import json


def replace(text, old, new, count=1):
    if text.count(old) != count:
        raise RuntimeError('Pinned renderer patch no longer matches: ' + old[:100])
    return text.replace(old, new)


def patch_interpreter(source):
    path = Path(source) / 'tcg/tcg.c'
    text = path.read_text(encoding='utf-8')
    # Native AArch64 literal loads reach +/-1MiB. TCI exit_tb/goto_tb
    # encode a signed20-bit BYTE offset: +/-512KiB. The upstream960KiB
    # split chunk cannot be used by TCI, even for a one-instruction TB.
    # Keep the proven adjacent allocator, including all overflow checks.
    text = replace(text,
        '        tcg_tb_meta_apart = !(v && (!strcmp(v, "off") || !strcmp(v, "0")));',
        '''#ifdef CONFIG_TCG_INTERPRETER
        (void)v;
        tcg_tb_meta_apart = false;
        fprintf(stderr, "[FIRMWARE-TCI-LAYOUT] metadata=adjacent signed-pcrel-bits=20 native-split=disabled\\n");
#else
        tcg_tb_meta_apart = !(v && (!strcmp(v, "off") || !strcmp(v, "0")));
#endif''')
    path.write_text(text, encoding='utf-8')


def patch_renderer(source, root):
    """Reuse Chestnut's native ES executor, replacing only EGL lifetime/lookup.

    Preserve its texture namespace, errors, pixels, ES1/ES2 dispatch, queue,
    shader handling and FBO bookkeeping. All replacements check the exact pin.
    """
    arm = Path(source) / 'hw/arm'
    path = arm / 'gles-host.c'
    text = path.read_text(encoding='utf-8')
    text = replace(text, '#include "qemu/osdep.h"', '''#include "qemu/osdep.h"
/* Select the shared native ES path; GLES_HOST_EGL denotes its context
 * wrapper contract here, not an EGL library or Android driver. */
#define GLES_HOST_EGL 1
#define GLES_HOST_EGL_ES 1
#define GLES_HOST_ONIOS 1''')
    text = replace(text, '#include <GLES/gl.h>\n#include <GLES/glext.h>',
                   '#include <OpenGLES/ES1/gl.h>\n#include <OpenGLES/ES1/glext.h>')
    text = replace(text, '#include <GLES3/gl3.h>',
                   '#include <OpenGLES/ES3/gl.h>\n#include <OpenGLES/ES3/glext.h>')
    text = replace(text, '#include "gles-host-egl.c.inc"',
                   '#include "gles-host-onios.c.inc"', count=2)
    path.write_text(text, encoding='utf-8')

    # Retain the upstream shared texture/context metadata and final-release
    # cleanup ordering; there is no EGL display, pbuffer or driver on iOS.
    text = (arm / 'gles-host-egl.c.inc').read_text(encoding='utf-8')
    start = text.index('typedef struct GLESEGLLevel')
    end = text.index('#ifndef __ANDROID__\n/* The desktop')
    text = '/* SPDX-License-Identifier: GPL-2.0-or-later\n * Derived from the pinned gles-host-egl.c.inc; native lifetime only. */\n' + \
           '#include "eagl-platform.h"\n#define GLES_DRIVER_RAW(name) name\n' + text[start:end]
    text = replace(text, '    EGLSurface surface;\n', '')
    text = replace(text, 'static EGLConfig gles_egl_config;\n', '')
    start = text.index('static bool gles_egl_current_check(void)')
    end = text.index('    CGLContextObj previous = gles_egl_current;', start)
    text = text[:start] + '''static int CGLSetCurrentContext(CGLContextObj c)
{
    if (gles_egl_current == c) return 0;
    if (onios_eagl_set_current(c ? c->context : NULL)) return -1;
''' + text[end:]
    text = replace(text, '    eglDestroyContext(gles_egl_display, c->context);\n    eglDestroySurface(gles_egl_display, c->surface);',
                   '    onios_eagl_release(c->context);')
    text += '''
static bool gles_egl_create(CGLContextObj share, unsigned api, CGLContextObj *out)
{
    static bool checked;
    *out = NULL;
    /* Protocol0 and NEW_CONTEXT without an API argument mean ES1. */
    if (!api) api = 1;
    if (!checked) {
        checked = true;
        fprintf(stderr, "[FIRMWARE-GRAPHICS] backend=chestnut-native-es platform=eagl api=1,2 readback=bounded\\n");
        /* First use runs under the renderer's foreground gate. No guest GL
         * objects exist yet. Test failures are reported, never fake draws. */
        onios_eagl_selftest();
    }
    if (api != 1 && api != 2) return false;
    CGLContextObj c = calloc(1, sizeof(*c));
    if (!c) return false;
    c->refs = 1;
    c->api = api;
    c->rectangle_zero = ++gles_egl_rectangle_zero;
    c->unpack_alignment = 4;
    c->textures = share ? share->textures : calloc(1, sizeof(*c->textures));
    if (!c->textures) { free(c); return false; }
    c->textures->refs++;
    if (!onios_eagl_create(api, share ? share->context : NULL, &c->context) || CGLSetCurrentContext(c)) {
        onios_eagl_release(c->context);
        if (!--c->textures->refs) free(c->textures);
        free(c);
        fprintf(stderr, "[FIRMWARE-GRAPHICS] create-context api=%u failed\\n", api);
        return false;
    }
    /* A non-null lifetime marker for the shared fence leaf; not an EGLDisplay. */
    gles_egl_display = (void *)1;
    c->next_context = c->textures->contexts;
    c->textures->contexts = c;
    *out = c;
    return true;
}
'''
    (arm / 'gles-host-onios.c.inc').write_text(text, encoding='utf-8')
    # Meson already compiles this platform leaf with the OpenGLES dependency.
    (arm / 'gles-host-eagl.c').write_text((Path(root) / 'firmware/engine/eagl-context.c').read_text(encoding='utf-8'), encoding='utf-8')
    (arm / 'eagl-platform.h').write_text((Path(root) / 'firmware/engine/eagl-platform.h').read_text(encoding='utf-8'), encoding='utf-8')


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
    text = replace(text, 'int qemu_ios_main(int argc, char **argv)\n{', 'void onios_init_complete(void);\nint qemu_ios_main(int argc, char **argv)\n{')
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
