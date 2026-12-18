"""Auditable iOS API adjustments to the pinned upstream renderer; no guest patches."""
from pathlib import Path
import json
import shutil
import subprocess
import sys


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
    from tci_dispatch import patch as patch_dispatch
    patch_dispatch(source, Path(__file__).resolve().parents[2])


def patch_tcti(source, root):
    """Use the pinned static AArch64 TCTI gadget backend."""
    source, root = Path(source), Path(root)
    nl = chr(10)
    backend = source / 'tcg/aarch64-tcti'
    backend.mkdir(parents=True, exist_ok=True)
    vendor = root / 'firmware/engine/tcti/aarch64-tcti'
    for name in ('tcg-target.c.inc', 'tcg-target.h', 'tcg-target-con-set.h',
                 'tcg-target-con-str.h', 'tcg-target-opc.h.inc',
                 'tcg-target-has.h', 'tcg-target-mo.h',
                 'tcti-gadget-gen.py'):
        shutil.copy2(vendor / name, backend / name)
    target_header = backend / 'tcg-target.h'
    header_text = target_header.read_text(encoding='utf-8')
    header_text = replace(header_text, '#define TCG_TARGET_HAS_direct_jump      1',
                          '/* TB chaining follows a mutable target pointer in the TCTI stream. */')
    target_header.write_text(header_text, encoding='utf-8')

    generated = subprocess.run([sys.executable, backend / 'tcti-gadget-gen.py'],
                               cwd=backend, check=True, text=True,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    print(generated.stdout, end='', flush=True)
    print(generated.stderr, end='', flush=True)
    expected = 'Generated 1134118 gadgets with 6587515 instructions (26350060 B).'
    if expected not in generated.stderr:
        raise RuntimeError('Pinned TCTI generator output changed unexpectedly')
    gadget_sources = sorted(path.name for path in backend.glob('tcti_*_gadgets.c'))
    if len(gadget_sources) != 27:
        raise RuntimeError('Unexpected TCTI C source count: ' + str(len(gadget_sources)))

    target = backend / 'tcg-target.c.inc'
    code = target.read_text(encoding='utf-8')
    old = nl.join(['static TCGConstraintSetIndex tcg_target_op_def(TCGOpcode op)', '{'])
    new = nl.join(['static TCGConstraintSetIndex tcg_target_op_def(TCGOpcode op, TCGType type, unsigned flags)',
                   '{', '    (void)type;', '    (void)flags;'])
    code = replace(code, old, new)
    old = nl.join(['static inline void tcg_out_call(TCGContext *s, const tcg_insn_unit *arg)',
                   '{', '    tcg_out_nullary_gadget(s, gadget_call);',
                   '    tcg_out64(s, (uintptr_t)arg);', '}'])
    new = nl.join(['static inline void tcg_out_call(TCGContext *s, const tcg_insn_unit *arg,',
                   '                                    const TCGHelperInfo *info)',
                   '{', '    (void)info;', '    tcg_out_nullary_gadget(s, gadget_call);',
                   '    tcg_out64(s, (uintptr_t)arg);', '}'])
    code = replace(code, old, new)
    marker = 'static void tcg_target_init(TCGContext *s)'
    nop_fill = nl.join(['static void tcg_out_nop_fill(tcg_insn_unit *p, int count)',
                        '{', '    memset(p, 0, sizeof(*p) * count);', '}', '', marker])
    code = replace(code, marker, nop_fill)
    old = nl.join([
        'void tb_target_set_jmp_target(uintptr_t tc_ptr, uintptr_t jmp_rx, uintptr_t jmp_rw, uintptr_t addr)',
        '{',
        '    /* Get a pointer to our immediate, which exists after a single pointer. */',
        '    uintptr_t immediate_addr = jmp_rw;',
        '',
        '    /* Patch it to be match our target address. */',
        '    qatomic_set((uint64_t *)immediate_addr, addr);',
        '}'])
    new = nl.join([
        'void tb_target_set_jmp_target(const TranslationBlock *tb, int n,',
        '                              uintptr_t jmp_rx, uintptr_t jmp_rw)',
        '{',
        '    /* TCTI follows the stable pointer to the mutable TB destination. */',
        '    (void)tb; (void)n; (void)jmp_rx; (void)jmp_rw;',
        '}'])
    code = replace(code, old, new)
    old = nl.join([
        '    case INDEX_op_goto_tb:',
        '',
        "        // If we're using a direct jump, we'll emit a " + '"relocation"' + " that can be usd",
        '        // to patch our gadget stream with the target address, later.',
        '        if (s->tb_jmp_insn_offset) {',
        '            // Emit our gadget.',
        '            tcg_out_nullary_gadget(s, gadget_br);',
        '',
        '            // Place our current instruction into our "relocation table", so it can',
        '            // be patched once we know where the branch will target...',
        '            s->tb_jmp_insn_offset[args[0]] = tcg_current_code_size(s);',
        '',
        '            // ... and emit our relocation.',
        '            tcg_out64(s, args[0]);',
        '',
        '',
        '        } else {',
        '            /* Indirect jump method. */',
        '            TODO();',
        '        }',
        '        set_jmp_reset_offset(s, args[0]);',
        '        break;'])
    new = nl.join([
        '    case INDEX_op_goto_tb:',
        '        /* Follow the stable pointer to this TB mutable destination. */',
        '        tcg_out_nullary_gadget(s, gadget_br);',
        '        tcg_out64(s, get_jmp_target_addr(s, args[0]));',
        '        set_jmp_reset_offset(s, args[0]);',
        '        break;'])
    code = replace(code, old, new)
    marker = '#include "tcti_gadgets.h"'
    code = replace(code, marker, marker + nl + '#define TLB_MASK_TABLE_OFS(mmuidx) tlb_mask_table_ofs(tcg_ctx, (mmuidx))')
    target.write_text(code, encoding='utf-8')

    options = source / 'meson_options.txt'
    text = options.read_text(encoding='utf-8')
    old = nl.join(["option('tcg_interpreter', type: 'boolean', value: false,",
                   "       description: 'TCG with bytecode interpreter (slow)')"])
    new = old + nl + nl.join(["option('tcg_threaded_interpreter', type: 'boolean', value: false,",
                              "       description: 'TCG with precompiled AArch64 threaded gadgets (no JIT)')"])
    options.write_text(replace(text, old, new), encoding='utf-8')

    path = source / 'meson.build'
    text = path.read_text(encoding='utf-8')
    old = nl.join(["  if get_option('tcg_interpreter')", "    tcg_arch = 'tci'", '  endif'])
    new = nl.join(["  if get_option('tcg_interpreter') and get_option('tcg_threaded_interpreter')",
                   "    error('TCI and TCTI are mutually exclusive')",
                   "  elif get_option('tcg_threaded_interpreter')",
                   "    if host_arch != 'aarch64'",
                   "      error('The pinned TCTI backend requires an AArch64 host')",
                   '    endif',
                   "    tcg_arch = 'aarch64-tcti'",
                   "  elif get_option('tcg_interpreter')",
                   "    tcg_arch = 'tci'", '  endif'])
    text = replace(text, old, new)
    old = "  config_host_data.set('CONFIG_TCG_INTERPRETER', tcg_arch == 'tci')"
    new = old + nl + "  config_host_data.set('CONFIG_TCG_THREADED_INTERPRETER', tcg_arch.endswith('tcti'))"
    path.write_text(replace(text, old, new), encoding='utf-8')

    tcg_meson = source / 'tcg/meson.build'
    text = tcg_meson.read_text(encoding='utf-8')
    old = nl.join(['endif', '', "tcg_ss.add(when: libdw, if_true: files('debuginfo.c'))"])
    source_lines = ["  'aarch64-tcti/" + name + "'," for name in gadget_sources]
    new = nl.join(['endif', '', "if get_option('tcg_threaded_interpreter')",
                   '  tcg_ss.add(files(', *source_lines, '  ))', 'endif', '',
                   "tcg_ss.add(when: libdw, if_true: files('debuginfo.c'))"])
    tcg_meson.write_text(replace(text, old, new), encoding='utf-8')

    # Both bytecode backends use a read/write, non-executable TB buffer.
    # Keep TCI-only libffi and call-frame code guarded by CONFIG_TCG_INTERPRETER.
    for name in ('tcg/tcg.c', 'tcg/region.c'):
        path = source / name
        text = path.read_text(encoding='utf-8')
        text = text.replace('#ifndef CONFIG_TCG_INTERPRETER',
                            '#if !defined(CONFIG_TCG_INTERPRETER) && !defined(CONFIG_TCG_THREADED_INTERPRETER)')
        if name.endswith('region.c'):
            text = text.replace('#ifdef CONFIG_TCG_INTERPRETER',
                                '#if defined(CONFIG_TCG_INTERPRETER) || defined(CONFIG_TCG_THREADED_INTERPRETER)')
        path.write_text(text, encoding='utf-8')

    path = source / 'include/tcg/tcg.h'
    text = path.read_text(encoding='utf-8')
    old = nl.join(['#ifdef CONFIG_TCG_INTERPRETER',
                   'uintptr_t tcg_qemu_tb_exec(CPUArchState *env, const void *tb_ptr);'])
    new = nl.join(['#if defined(CONFIG_TCG_INTERPRETER) || defined(CONFIG_TCG_THREADED_INTERPRETER)',
                   'uintptr_t tcg_qemu_tb_exec(CPUArchState *env, const void *tb_ptr);'])
    path.write_text(replace(text, old, new), encoding='utf-8')

    path = source / 'include/accel/tcg/getpc.h'
    text = path.read_text(encoding='utf-8')
    old = nl.join(['#ifdef CONFIG_TCG_INTERPRETER',
                   'extern __thread uintptr_t tci_tb_ptr;',
                   '# define GETPC() tci_tb_ptr',
                   '#else'])
    new = nl.join(['#ifdef CONFIG_TCG_THREADED_INTERPRETER',
                   'extern __thread uintptr_t tcti_call_return_address;',
                   '# define GETPC() tcti_call_return_address',
                   '#elif defined(CONFIG_TCG_INTERPRETER)',
                   'extern __thread uintptr_t tci_tb_ptr;',
                   '# define GETPC() tci_tb_ptr',
                   '#else'])
    path.write_text(replace(text, old, new), encoding='utf-8')

    path = source / 'include/disas/dis-asm.h'
    text = path.read_text(encoding='utf-8')
    line = 'int print_insn_tci(bfd_vma, disassemble_info*);'
    path.write_text(replace(text, line, line + nl + 'int print_insn_tcti(bfd_vma, disassemble_info*);'), encoding='utf-8')

    path = source / 'disas/disas-host.c'
    text = path.read_text(encoding='utf-8')
    old = nl.join(['#if defined(CONFIG_TCG_INTERPRETER)',
                   '    s->info.print_insn = print_insn_tci;'])
    new = nl.join(['#if defined(CONFIG_TCG_THREADED_INTERPRETER)',
                   '    s->info.print_insn = print_insn_tcti;',
                   '#elif defined(CONFIG_TCG_INTERPRETER)',
                   '    s->info.print_insn = print_insn_tci;'])
    path.write_text(replace(text, old, new), encoding='utf-8')

    return {'gadgets': 1134118, 'host_instructions': 6587515,
            'nominal_text_bytes': 26350060, 'compiled_units': len(gadget_sources)}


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
    text = replace(text, '''#else
static bool gles_platform_attach_iosurface(void) { return false; }
static void *gles_platform_frame_lock(size_t *stride) { return NULL; }
static void gles_platform_frame_unlock(void) {}
#endif''', '''#elif defined(GLES_HOST_ONIOS)
#include "onios-surface.inc"
#else
static bool gles_platform_attach_iosurface(void) { return false; }
static void *gles_platform_frame_lock(size_t *stride) { return NULL; }
static void gles_platform_frame_unlock(void) {}
#endif''')
    text = replace(text, '''    glFinish();
    bool read = gles_read_pixels''', '''    /* glReadPixels itself waits for the drawable; no prior global drain. */
    bool read = gles_read_pixels''')
    text = replace(text, '''        glFinish();
        if (sample) {
            sample->path = 2;''', '''        /* Synchronous readback below already waits for these pixels. */
        if (sample) {
            sample->path = 2;''')
    text = replace(text, '''        gles_ahb_free(&gh.ahb);
#endif
    }

    GLenum init_status''', '''        gles_ahb_free(&gh.ahb);
#endif
#ifdef GLES_HOST_ONIOS
        onios_eagl_surface_release(gles_egl_current->frame_surface);
        gles_egl_current->frame_surface = NULL;
#endif
    }

    GLenum init_status''')
    path.write_text(text, encoding='utf-8')

    # Resize storage transactionally: only publish the new mapping once the
    # complete framebuffer passes; a failed resize retains the previous one.
    path = arm / 'gles-host-drawable-storage.c.inc'
    text = path.read_text(encoding='utf-8')
    text = replace(text, '    bool mapped = false;', '    bool mapped = false;\n    void *onios_surface = NULL;')
    text = replace(text, '    if (!mapped) {\n        glTexImage2D', '''#ifdef GLES_HOST_ONIOS
    mapped = !gles_no_iosurface && onios_surface_attach(width, height, &onios_surface);
#endif
    if (!mapped) {
        glTexImage2D''')
    text = replace(text, '    error = glGetError();', '''#ifdef GLES_HOST_ONIOS
    if (mapped && status != GL_FRAMEBUFFER_COMPLETE_EXT) {
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA, width, height, 0, GL_RGBA, GL_UNSIGNED_BYTE, NULL);
        onios_eagl_surface_release(onios_surface); onios_surface = NULL;
        mapped = false;
        status = glCheckFramebufferStatusEXT(GL_FRAMEBUFFER_EXT);
    }
#endif
    error = glGetError();''')
    text = replace(text, '        gh.iosurface = mapped;', '''        gh.iosurface = mapped;
#ifdef GLES_HOST_ONIOS
        onios_eagl_surface_release(gles_egl_current->frame_surface);
        gles_egl_current->frame_surface = onios_surface;
        onios_surface = NULL;
#endif''')
    text = replace(text, '    } else {\n#ifdef GLES_HOST_AHB', '''    } else {
        onios_eagl_surface_release(onios_surface);
#ifdef GLES_HOST_AHB''')
    path.write_text(text, encoding='utf-8')

    # Retain the upstream shared texture/context metadata and final-release
    # cleanup ordering; there is no EGL display, pbuffer or driver on iOS.
    text = (arm / 'gles-host-egl.c.inc').read_text(encoding='utf-8')
    start = text.index('typedef struct GLESEGLLevel')
    end = text.index('#ifndef __ANDROID__\n/* The desktop')
    text = '/* SPDX-License-Identifier: GPL-2.0-or-later\n * Derived from the pinned gles-host-egl.c.inc; native lifetime only. */\n' + \
           '#include "eagl-platform.h"\n#define GLES_DRIVER_RAW(name) name\n' + text[start:end]
    text = replace(text, '    EGLSurface surface;\n', '')
    text = replace(text, '    EGLContext context;', '    EGLContext context;\n    void *frame_surface;')
    text = replace(text, 'static EGLConfig gles_egl_config;\n', '')
    start = text.index('static bool gles_egl_current_check(void)')
    end = text.index('    CGLContextObj previous = gles_egl_current;', start)
    text = text[:start] + '''static int CGLSetCurrentContext(CGLContextObj c)
{
    if (gles_egl_current == c) return 0;
    if (onios_eagl_set_current(c ? c->context : NULL)) return -1;
''' + text[end:]
    text = replace(text, '    eglDestroyContext(gles_egl_display, c->context);\n    eglDestroySurface(gles_egl_display, c->surface);',
                   '    onios_eagl_release(c->context);\n    onios_eagl_surface_release(c->frame_surface);')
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
    (arm / 'onios-surface.inc').write_text((Path(root) / 'firmware/engine/eagl-surface.inc').read_text(encoding='utf-8'), encoding='utf-8')
    path = arm / 'gles-host-queue.c.inc'
    text = path.read_text(encoding='utf-8')
    text = replace(text, 'static void *glq_worker(void *opaque)\n{',
                   'static void *glq_worker(void *opaque)\n{\n    onios_thread_role("graphics");')
    path.write_text(text, encoding='utf-8')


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
    text = replace(text, '    qemu_init(argc, argv);', '''    /* Bounded upstream profiling; actual GL/frame activity, no guest tracing. */
    g_setenv("IT_GLES_PROF", "1", TRUE);
    g_setenv("LT_GL_THREAD", "on", TRUE);
    g_setenv("LT_GL_THREAD_LOG", "1", TRUE);
    qemu_init(argc, argv);''')
    text = replace(text, '    qemu_init(argc, argv);', '    qemu_init(argc, argv);\n    onios_init_complete();')
    text = replace(text, 'int qemu_ios_main(int argc, char **argv)\n{', 'void onios_init_complete(void);\nint qemu_ios_main(int argc, char **argv)\n{')
    text = replace(text, 'void onios_init_complete(void);', '''void onios_init_complete(void);
void onios_progress_start(void);
void onios_progress_stop(void);''')
    text = replace(text, '    qemu_ios_ui_vm_started();', '    qemu_ios_ui_vm_started();\n    onios_progress_start();')
    text = replace(text, '    qemu_ios_ui_vm_stopped();', '    onios_progress_stop();\n    qemu_ios_ui_vm_stopped();')
    text = replace(text, '    autostart = 1;', '''    bool preparation_start_paused = false;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "-S")) {
            preparation_start_paused = true;
            break;
        }
    }
    if (!preparation_start_paused) {
        autostart = 1;
    }
    fprintf(stderr, "[FIRMWARE-START-MODE] paused=%d\\n", preparation_start_paused);''')
    path.write_text(text, encoding='utf-8')
    path = Path(source)/'accel/tcg/tcg-accel-ops-rr.c'
    text = path.read_text(encoding='utf-8')
    text = replace(text, 'static void *rr_cpu_thread_fn(void *arg)\n{',
                   'void onios_thread_role(const char *role);\nstatic void *rr_cpu_thread_fn(void *arg)\n{\n    onios_thread_role("vcpu");')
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
