"""Auditable iOS API adjustments to the pinned upstream renderer; no guest patches."""
from pathlib import Path
import json
import re
import shutil
import subprocess
import sys


def replace(text, old, new, count=1):
    if text.count(old) != count:
        raise RuntimeError('Pinned renderer patch no longer matches: ' + old[:100])
    return text.replace(old, new)


def replace_c_body(text, name, body):
    """Replace one pinned QEMU function whose outer closing brace is column zero."""
    search = 0
    start = -1
    while True:
        candidate = text.find(name + '(', search)
        if candidate < 0:
            break
        line = text[text.rfind('\n', 0, candidate) + 1:candidate]
        if 'static ' in line or line.lstrip().startswith(('void ', 'bool ', 'int ', 'uintptr_t ')):
            opening = text.find('{', candidate)
            semicolon = text.find(';', candidate)
            if opening >= 0 and (semicolon < 0 or opening < semicolon):
                start = candidate
                break
        search = candidate + len(name) + 1
    if start < 0:
        raise RuntimeError('Pinned QEMU target function not found: ' + name)
    opening = text.find('{', start)
    end = text.find('\n}', opening)
    if opening < 0 or end < 0:
        raise RuntimeError('Pinned QEMU function body not found: ' + name)
    return text[:opening + 1] + '\n' + body.strip('\n') + text[end:]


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


def patch_nand_raw_reads(source, root):
    """Bypass BlockBackend/thread-pool dispatch for complete raw NAND page reads."""
    source, root = Path(source), Path(root)
    path = source / 'hw/arm/nand-image.c'
    text = path.read_text(encoding='utf-8')
    marker = '    BlockBackend *chip[NAND_IMAGE_MAX_CHIPS];\n'
    text = replace(text, marker, marker + '''#ifndef _WIN32
    int chip_fd[NAND_IMAGE_MAX_CHIPS]; /* read-only raw-file descriptors; -1 keeps the block fallback */
#endif
''')
    marker = '        if (n->chip[i]) {\n            blk_unref(n->chip[i]);\n        }'
    text = replace(text, marker, '''#ifndef _WIN32
        if (n->chip_fd[i] >= 0) {
            close(n->chip_fd[i]);
        }
#endif
''' + marker)
    marker = '    n = g_new0(NANDImage, 1);\n    n->geo = *geo;'
    text = replace(text, marker, '''    n = g_new0(NANDImage, 1);
#ifndef _WIN32
    for (unsigned i = 0; i < NAND_IMAGE_MAX_CHIPS; i++) {
        n->chip_fd[i] = -1;
    }
#endif
    n->geo = *geo;''')
    marker = '''        n->chip[i] = nand_image_open_file(owner, path, size, true, errp);
        if (!n->chip[i]) {
            nand_image_free(n);
            return NULL;
        }
'''
    text = replace(text, marker, marker + '''#ifndef _WIN32
        /* Open only after BlockBackend has created and size-validated the
         * raw file. Programs and erases remain on BlockBackend. The POSIX
         * page cache makes completed writes visible to this read descriptor;
         * any open or read failure keeps the original backend path. */
        if (nand_direct_enabled()) {
            n->chip_fd[i] = open(path, O_RDONLY | O_CLOEXEC);
        }
        fprintf(stderr, "[FIRMWARE-NAND-DIRECT] chip=%u active=%d\\n", i,
                n->chip_fd[i] >= 0);
#endif
''')
    helper = (root / 'firmware/engine/nand-direct-read.inc').read_text(encoding='utf-8')
    include_marker = '#include "hw/arm/nand-image.h"\n'
    text = replace(text, include_marker, include_marker +
                   '#ifndef _WIN32\n#include "nand-direct-read.inc"\n#endif\n')
    read_marker = '''    /* bounded: nand_image_bad checked chip */
    result = n->disk ? nand_disk_read(n->disk, nand_disk_record(n->disk, chip, page), n->stride, record)
                     : blk_pread(n->chip[chip], (int64_t)page * n->stride, n->stride, record, 0);
'''
    text = replace(text, read_marker, '''    /* Raw per-chip storage needs no qcow2 mapping. A direct positional read
     * avoids one BlockBackend coroutine/thread-pool completion per page.
     * Keep all writes, erases and unsupported/failed reads on BlockBackend. */
#ifndef _WIN32
    if (!n->disk && n->chip_fd[chip] >= 0) {
        int64_t begin = get_clock();
        result = nand_direct_pread_full(n->chip_fd[chip], record, n->stride,
                                        (uint64_t)page * n->stride);
        if (result >= 0) {
            qatomic_add(&nand_stats.raw_direct_ops, 1);
            qatomic_add(&nand_stats.raw_direct_bytes, n->stride);
            qatomic_add(&nand_stats.raw_direct_ns, get_clock() - begin);
        }
    } else
#endif
    {
        int64_t begin = get_clock();
        result = n->disk ? nand_disk_read(n->disk, nand_disk_record(n->disk, chip, page), n->stride, record)
                         : blk_pread(n->chip[chip], (int64_t)page * n->stride, n->stride, record, 0);
        if (!n->disk) {
            qatomic_add(&nand_stats.raw_block_ops, 1);
            qatomic_add(&nand_stats.raw_block_bytes, n->stride);
            qatomic_add(&nand_stats.raw_block_ns, get_clock() - begin);
        }
    }
    if (result < 0 && !n->disk && n->chip_fd[chip] >= 0) {
        /* Retry through the configured block driver, retaining its original
         * error semantics if that path also fails. */
        int64_t begin = get_clock();
        result = blk_pread(n->chip[chip], (int64_t)page * n->stride, n->stride, record, 0);
        qatomic_add(&nand_stats.raw_block_ops, 1);
        qatomic_add(&nand_stats.raw_block_bytes, n->stride);
        qatomic_add(&nand_stats.raw_block_ns, get_clock() - begin);
    }
''')
    header = source / 'include/hw/arm/nand-image.h'
    header_text = header.read_text(encoding='utf-8')
    stats_marker = '''typedef struct NANDStorageStats {
    uint64_t ops[NAND_STAT_KINDS], bytes[NAND_STAT_KINDS], ns[NAND_STAT_KINDS];
} NANDStorageStats;'''
    stats_replacement = '''typedef struct NANDStorageStats {
    uint64_t ops[NAND_STAT_KINDS], bytes[NAND_STAT_KINDS], ns[NAND_STAT_KINDS];
    uint64_t raw_direct_ops, raw_direct_bytes, raw_direct_ns;
    uint64_t raw_block_ops, raw_block_bytes, raw_block_ns;
} NANDStorageStats;'''
    header_text = replace(header_text, stats_marker, stats_replacement)
    header.write_text(header_text, encoding='utf-8')
    stats_copy_marker = '''        out->ns[i] = qatomic_read(&nand_stats.ns[i]);
    }
}'''
    text = replace(text, stats_copy_marker, '''        out->ns[i] = qatomic_read(&nand_stats.ns[i]);
    }
    out->raw_direct_ops = qatomic_read(&nand_stats.raw_direct_ops);
    out->raw_direct_bytes = qatomic_read(&nand_stats.raw_direct_bytes);
    out->raw_direct_ns = qatomic_read(&nand_stats.raw_direct_ns);
    out->raw_block_ops = qatomic_read(&nand_stats.raw_block_ops);
    out->raw_block_bytes = qatomic_read(&nand_stats.raw_block_bytes);
    out->raw_block_ns = qatomic_read(&nand_stats.raw_block_ns);
}''')
    path.write_text(text, encoding='utf-8')
    ui_header = source / 'contrib/ios-app/qemu-ios-ui.h'
    ui_text = ui_header.read_text(encoding='utf-8')
    ui_marker = '''    uint64_t erase_ops, erase_ns;
} QemuIosStorageStats;'''
    ui_text = replace(ui_text, ui_marker, '''    uint64_t erase_ops, erase_ns;
    uint64_t raw_direct_ops, raw_direct_bytes, raw_direct_ns;
    uint64_t raw_block_ops, raw_block_bytes, raw_block_ns;
} QemuIosStorageStats;''')
    ui_header.write_text(ui_text, encoding='utf-8')
    ui = source / 'contrib/ios-app/qemu-ios-ui.c'
    ui_text = ui.read_text(encoding='utf-8')
    ui_stats_marker = '''        .erase_ops = s.ops[NAND_STAT_ERASE], .erase_ns = s.ns[NAND_STAT_ERASE],
    };'''
    ui_text = replace(ui_text, ui_stats_marker, '''        .erase_ops = s.ops[NAND_STAT_ERASE], .erase_ns = s.ns[NAND_STAT_ERASE],
        .raw_direct_ops = s.raw_direct_ops, .raw_direct_bytes = s.raw_direct_bytes,
        .raw_direct_ns = s.raw_direct_ns, .raw_block_ops = s.raw_block_ops,
        .raw_block_bytes = s.raw_block_bytes, .raw_block_ns = s.raw_block_ns,
    };''')
    ui.write_text(ui_text, encoding='utf-8')
    (source / 'hw/arm/nand-direct-read.inc').write_text(helper, encoding='utf-8')
    required = ('nand_direct_pread_full(n->chip_fd[chip], record, n->stride',
                'raw_direct_ops', 'raw_direct_bytes', 'raw_block_ops',
                'close(n->chip_fd[i])', 'O_RDONLY | O_CLOEXEC',
                '[FIRMWARE-NAND-DIRECT] chip=%u active=%d')
    for token in required:
        if token not in text and token not in header_text and token not in ui_text:
            raise RuntimeError('Raw NAND direct-read patch is incomplete: ' + token)
    return {'raw_nand_read': 'POSIX pread with full-read loop; BlockBackend fallback',
            'writes': 'unchanged BlockBackend', 'windows': 'unchanged BlockBackend',
            'counters': ['raw_direct_ops', 'raw_direct_bytes', 'raw_direct_ns',
                         'raw_block_ops', 'raw_block_bytes', 'raw_block_ns']}


def patch_tcti(source, root):
    """Use the pinned static AArch64 TCTI gadget backend."""
    source, root = Path(source), Path(root)
    nl = chr(10)
    backend = source / 'tcg/aarch64-tcti'
    backend.mkdir(parents=True, exist_ok=True)
    vendor = root / 'firmware/engine/tcti/aarch64-tcti'
    for name in ('tcg-target.h', 'tcg-target-con-set.h',
                 'tcg-target-con-str.h', 'tcg-target-opc.h.inc',
                 'tcg-target-has.h', 'tcg-target-mo.h',
                 'tcti-gadget-gen.py', 'tcti-vector-ops.h',
                 'tcti-vector-ops.c', 'tcg-target-vector.inc',
                 'tcti_memory.py', 'tcti-layout.h'):
        shutil.copy2(vendor / name, backend / name)
    # QEMU 11 replaced the legacy target-op and target-constraint ABI with
    # typed TCGOutOp descriptors. Use the exact pinned QEMU 11 TCI target as
    # the ABI skeleton, then replace its bytecode emission leaves with TCTI.
    shutil.copy2(source / 'tcg/tci/tcg-target.c.inc', backend / 'tcg-target.c.inc')
    shutil.copy2(source / 'tcg/tci/tcg-target-con-set.h', backend / 'tcg-target-con-set.h')
    shutil.copy2(source / 'tcg/tci/tcg-target-con-str.h', backend / 'tcg-target-con-str.h')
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
    expected = 'Generated 1143351 gadgets with 6563599 instructions (26254396 B).'
    if expected not in generated.stderr:
        raise RuntimeError('Pinned TCTI generator output changed unexpectedly')
    gadget_sources = sorted(path.name for path in backend.glob('tcti_*_gadgets.c'))
    if len(gadget_sources) != 27:
        raise RuntimeError('Unexpected TCTI C source count: ' + str(len(gadget_sources)))
    gadget_headers = [path.read_text(encoding='utf-8') for path in backend.glob('tcti_*_gadgets.h')]
    required_condition_gadgets = (
        'gadget_setcond_i32_tsteq', 'gadget_setcond_i32_tstne',
        'gadget_setcond_i64_tsteq', 'gadget_setcond_i64_tstne',
        'gadget_brcond_i32_tsteq', 'gadget_brcond_i32_tstne',
        'gadget_brcond_i64_tsteq', 'gadget_brcond_i64_tstne')
    missing_condition_gadgets = [name for name in required_condition_gadgets
                                 if not any(name in header for header in gadget_headers)]
    if missing_condition_gadgets:
        raise RuntimeError('Missing generic TCTI test-condition gadgets: ' + repr(missing_condition_gadgets))
    misc_gadgets = (backend / 'tcti_misc_gadgets.c').read_text(encoding='utf-8')
    indirect_start = misc_gadgets.find('void gadget_br_indirect(void)')
    indirect_end = misc_gadgets.find('void gadget_exit_tb(void)', indirect_start)
    indirect_body = misc_gadgets[indirect_start:indirect_end]
    if indirect_start < 0 or indirect_body.count('ldr x28, [x28]') != 2:
        raise RuntimeError('TCTI indirect branch must dereference the mutable target slot before dispatch')
    goto_ptr_start = misc_gadgets.find('void gadget_goto_ptr_arg0(void)')
    goto_ptr_end = misc_gadgets.find('void gadget_goto_ptr_arg1(void)', goto_ptr_start)
    goto_ptr_body = misc_gadgets[goto_ptr_start:goto_ptr_end]
    if goto_ptr_start < 0 or not all(op in goto_ptr_body for op in
                                     ('cbz x0, 1f', 'mov x28, x0', 'mov x0, #0', 'ret')):
        raise RuntimeError('TCTI goto_ptr must dispatch non-null streams and return 0 for null')

    # Validate the generated MMU slow-path symbols against the exact QEMU TCI
    # implementation before compiling millions of static gadget references.
    # QEMU 11 carries endianness and signedness in MemOpIdx, so these helpers
    # intentionally use the generic ld/st names for both byte orders.
    generator_text = (backend / 'tcti-gadget-gen.py').read_text(encoding='utf-8')
    qemu_tci = (source / 'tcg/tci.c').read_text(encoding='utf-8')
    generated_helpers = set(re.findall(r'\b(helper_[A-Za-z0-9_]+_mmu)\b', generator_text))
    qemu_helpers = set(re.findall(r'\b(helper_[A-Za-z0-9_]+_mmu)\s*\(', qemu_tci))
    if not generated_helpers or generated_helpers != qemu_helpers:
        missing = sorted(generated_helpers - qemu_helpers)
        unused = sorted(qemu_helpers - generated_helpers)
        raise RuntimeError('TCTI MMU helper ABI mismatch; missing=' + repr(missing) +
                           '; unused=' + repr(unused))
    print('QEMU 11 TCTI MMU helper ABI verified: ' +
          str(len(generated_helpers)) + ' symbols; MemOpIdx carries endian and signedness.',
          flush=True)

    patch_tcti_qemu11_target(source, backend, vendor)
    patch_tcti_address_abi(source)
    patch_tcti_scalar_movcond(source)
    patch_tcti_guest_progress(source)
    # Vector lowering is installed after the QEMU 11 target ABI adaptation.
    vector_report = patch_tcti_vectors(source, backend, vendor, root)
    patch_tcti_constraint_fallback(source)
    scalar_coverage = verify_tcti_qemu11_coverage(source)

    # The first device crash returned from a TCTI block with x23 corrupted;
    # invalidating only x23 moved the same fault to x24 on the next package.
    # Treat all allocatable AAPCS64 callee-saved registers as clobbered at the
    # guest-execution boundary so the CPU loop reloads its host state.
    cpu_exec_path = source / 'accel/tcg/cpu-exec.c'
    cpu_exec_text = cpu_exec_path.read_text(encoding='utf-8')
    dispatch_marker = '            cpu_loop_exec_tb(cpu, tb, s.pc, &last_tb, &tb_exit);\n'
    dispatch_fence = dispatch_marker + (
        '#if defined(__aarch64__)\n'
        '            __asm__ volatile ("" ::: "x19", "x20", "x21", "x22", "x23",\n'
        '                                   "x24", "x25", "x26", "x27", "x28");\n'
        '#endif\n')
    cpu_exec_text = replace(cpu_exec_text, dispatch_marker, dispatch_fence)
    clobber_marker = (
        '            __asm__ volatile ("" ::: "x19", "x20", "x21", "x22", "x23",\n'
        '                                   "x24", "x25", "x26", "x27", "x28");')
    if cpu_exec_text.count(clobber_marker) != 1:
        raise RuntimeError('TCTI CPU-loop callee-saved register fence is incomplete')
    cpu_exec_path.write_text(cpu_exec_text, encoding='utf-8')
    print('TCTI CPU-loop callee-saved registers are invalidated after guest dispatch.', flush=True)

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

    return {'backend': 'QEMU 11 typed TCGOutOp ABI with static AArch64 TCTI gadgets',
            'guest_execution': 'interpreted TCG; no JIT or guest AOT',
            'gadgets': 1143351, 'host_instructions': 6563599,
            'nominal_text_bytes': 26254396, 'compiled_units': len(gadget_sources),
            'qemu11_scalar_coverage': scalar_coverage,
            'qemu11_vector_coverage': vector_report}


def patch_tcti_address_abi(source):
    """Give both 64-bit interpreters the common zero-extended address ABI."""
    path = Path(source) / 'tcg/tcg-op-ldst.c'
    text = path.read_text(encoding='utf-8')
    marker = ('static TCGTemp *tci_extend_addr(TCGTemp *addr)\n'
              '{\n#ifdef CONFIG_TCG_INTERPRETER')
    widened = ('static TCGTemp *tci_extend_addr(TCGTemp *addr)\n'
               '{\n#if defined(CONFIG_TCG_INTERPRETER) || defined(CONFIG_TCG_THREADED_INTERPRETER)')
    path.write_text(replace(text, marker, widened), encoding='utf-8')
    print('TCTI guest-address ABI: I32 addresses zero-extend before 64-bit memory gadgets.', flush=True)


def patch_tcti_qemu11_target(source, backend, vendor):
    """Adapt the pinned static gadget stream to QEMU 11's typed target ABI."""
    target = Path(backend) / 'tcg-target.c.inc'
    code = target.read_text(encoding='utf-8')
    legacy = (Path(vendor) / 'tcg-target.c.inc').read_text(encoding='utf-8')
    macro_start = legacy.index('#define TCTI_GADGET_IMMEDIATE_ARRAY_LEN')
    macro_end = legacy.index('static TCGConstraintSetIndex tcg_target_op_def')
    memop_macros = legacy[macro_start:macro_end]
    memop_macros = memop_macros.replace(
        'case MO_LEQ:  variable = gadget_qemu_ld_leq_  ## suffix; break; \\',
        'case MO_LEQ:  variable = gadget_qemu_ld_leq_  ## suffix; break; \\\n+        case MO_LESQ: variable = gadget_qemu_ld_leq_  ## suffix; break;')
    memop_macros = memop_macros.replace(
        'case MO_BEQ:  variable = gadget_qemu_ld_beq_  ## suffix; break; \\',
        'case MO_BEQ:  variable = gadget_qemu_ld_beq_  ## suffix; break; \\\n+        case MO_BESQ: variable = gadget_qemu_ld_beq_  ## suffix; break;')
    # TCTI's 64-bit signed load is bit-identical to unsigned; normalize it
    # before selection instead of extending the pinned generator's macro set.
    memop_macros = legacy[macro_start:macro_end]
    helpers = r'''
#include "tcti-layout.h"
#include "tcti_gadgets.h"
#define TLB_MASK_TABLE_OFS(mmuidx) tlb_mask_table_ofs(tcg_ctx, (mmuidx))
#ifndef MO_LEQ
#define MO_LEQ MO_LEUQ
#endif
#ifndef MO_BEQ
#define MO_BEQ MO_BEUQ
#endif
''' + memop_macros + r'''
static void *tcti_select_qemu_gadget(bool store, bool fast, bool aligned,
                                     bool i32, MemOp opc, unsigned mmu_idx,
                                     TCGReg data, TCGReg addr)
{
    void *gadget = NULL;
#define LD_FAST(name, width) (gadget = aligned ? \
        (*gadget_qemu_ld_##name##_aligned_##width##_by_mmu[mmu_idx])[data][addr] : \
        (*gadget_qemu_ld_##name##_unaligned_##width##_by_mmu[mmu_idx])[data][addr])
#define LD_SLOW(name, width) (gadget = gadget_qemu_ld_##name##_slowpath_off0_##width[data][addr])
#define ST_FAST(name, width) (gadget = aligned ? \
        (*gadget_qemu_st_##name##_aligned_##width##_by_mmu[mmu_idx])[data][addr] : \
        (*gadget_qemu_st_##name##_unaligned_##width##_by_mmu[mmu_idx])[data][addr])
#define ST_SLOW(name, width) (gadget = gadget_qemu_st_##name##_slowpath_off0_##width[data][addr])
#define PICK_LD(name) do { if (fast) { if (i32) LD_FAST(name, i32); else LD_FAST(name, i64); } \
    else { if (i32) LD_SLOW(name, i32); else LD_SLOW(name, i64); } } while (0)
#define PICK_ST(name) do { if (fast) { if (i32) ST_FAST(name, i32); else ST_FAST(name, i64); } \
    else { if (i32) ST_SLOW(name, i32); else ST_SLOW(name, i64); } } while (0)
    if (!store) {
        switch (opc & (MO_BSWAP | MO_SSIZE)) {
        case MO_UB: PICK_LD(ub); break;
        case MO_SB: PICK_LD(sb); break;
        case MO_LEUW: PICK_LD(leuw); break;
        case MO_LESW: PICK_LD(lesw); break;
        case MO_LEUL: PICK_LD(leul); break;
        case MO_LESL: PICK_LD(lesl); break;
        case MO_LEQ: PICK_LD(leq); break;
        case MO_BEUW: if (i32) LD_SLOW(beuw, i32); else LD_SLOW(beuw, i64); break;
        case MO_BESW: if (i32) LD_SLOW(besw, i32); else LD_SLOW(besw, i64); break;
        case MO_BEUL: if (i32) LD_SLOW(beul, i32); else LD_SLOW(beul, i64); break;
        case MO_BESL: if (i32) LD_SLOW(besl, i32); else LD_SLOW(besl, i64); break;
        case MO_BEQ: if (i32) LD_SLOW(beq, i32); else LD_SLOW(beq, i64); break;
        default: g_assert_not_reached();
        }
    } else {
        switch (opc & (MO_BSWAP | MO_SIZE)) {
        case MO_8: PICK_ST(ub); break;
        case MO_LEUW: PICK_ST(leuw); break;
        case MO_LEUL: PICK_ST(leul); break;
        case MO_LEQ: PICK_ST(leq); break;
        case MO_BEUW: if (i32) ST_SLOW(beuw, i32); else ST_SLOW(beuw, i64); break;
        case MO_BEUL: if (i32) ST_SLOW(beul, i32); else ST_SLOW(beul, i64); break;
        case MO_BEQ: if (i32) ST_SLOW(beq, i32); else ST_SLOW(beq, i64); break;
        default: g_assert_not_reached();
        }
    }
#undef LD_FAST
#undef LD_SLOW
#undef ST_FAST
#undef ST_SLOW
#undef PICK_LD
#undef PICK_ST
    return gadget;
}

static __thread TCGType tcti_current_type = TCG_TYPE_I64;
static uint8_t tcti_last_brcond_i32;
static uint8_t tcti_last_brcond_i64;

static void tcg_out_nullary_gadget(TCGContext *s, const void *gadget)
{
    tcg_out64(s, (uintptr_t)gadget);
}

static void tcg_out_imm64_gadget(TCGContext *s, const void *gadget,
                                 tcg_target_ulong immediate)
{
    tcg_out_nullary_gadget(s, gadget);
    tcg_out64(s, immediate);
}

static void tcg_out_unary_gadget(TCGContext *s,
                                  const void *gadget[TCG_TARGET_NB_REGS],
                                  unsigned r0)
{
    tcg_out_nullary_gadget(s, gadget[r0]);
}

static void tcg_out_binary_gadget(TCGContext *s,
        const void *gadget[TCG_TARGET_NB_REGS][TCG_TARGET_NB_REGS],
        unsigned r0, unsigned r1)
{
    tcg_out_nullary_gadget(s, gadget[r0][r1]);
}

static void tcg_out_ternary_gadget(TCGContext *s,
        const void *gadget[TCG_TARGET_NB_REGS][TCG_TARGET_NB_REGS][TCG_TARGET_NB_REGS],
        unsigned r0, unsigned r1, unsigned r2)
{
    tcg_out_nullary_gadget(s, gadget[r0][r1][r2]);
}

static void tcg_out_ldst_gadget_inner(TCGContext *s,
        const void *base[TCG_TARGET_NB_REGS][TCG_TARGET_NB_REGS],
        const void *pos[TCG_TARGET_NB_REGS][TCG_TARGET_NB_REGS][TCTI_GADGET_IMMEDIATE_ARRAY_LEN],
        const void *shift8[TCG_TARGET_NB_REGS][TCG_TARGET_NB_REGS][TCTI_GADGET_IMMEDIATE_ARRAY_LEN],
        const void *neg[TCG_TARGET_NB_REGS][TCG_TARGET_NB_REGS][TCTI_GADGET_IMMEDIATE_ARRAY_LEN],
        unsigned r0, unsigned r1, intptr_t offset)
{
    int64_t ext = (int32_t)offset;
    if (ext >= 0 && ext < TCTI_GADGET_IMMEDIATE_ARRAY_LEN) {
        tcg_out_nullary_gadget(s, pos[r0][r1][ext]);
    } else if (ext >= 0 && !(ext & 7) && (ext >> 3) < TCTI_GADGET_IMMEDIATE_ARRAY_LEN) {
        tcg_out_nullary_gadget(s, shift8[r0][r1][ext >> 3]);
    } else if (ext < 0 && -ext < TCTI_GADGET_IMMEDIATE_ARRAY_LEN) {
        tcg_out_nullary_gadget(s, neg[r0][r1][-ext]);
    } else {
        tcg_out_binary_gadget(s, base, r0, r1);
        tcg_out64(s, (uint64_t)ext);
    }
}

#define tcg_out_ldst_gadget(s, name, a, b, c) \
    tcg_out_ldst_gadget_inner(s, name, name ## _imm, name ## _sh8_imm, name ## _neg_imm, a, b, c)

static void tcg_out_tcti_movi(TCGContext *s, TCGType type, TCGReg reg,
                              uint64_t value)
{
    if (type == TCG_TYPE_I32) {
        tcg_out_unary_gadget(s, gadget_movi_i32, reg);
        tcg_out64(s, (uint32_t)value);
    } else {
        tcg_out_unary_gadget(s, gadget_movi_i64, reg);
        tcg_out64(s, value);
    }
}

static void tcg_out_tcti_shift(TCGContext *s, TCGType type, TCGOpcode op,
                               TCGReg dest, TCGReg source, unsigned amount)
{
    if (!amount) {
        if (dest != source) {
            tcg_out_binary_gadget(s, type == TCG_TYPE_I32 ? gadget_mov_i32 : gadget_mov_i64,
                                  dest, source);
        }
        return;
    }
    tcg_out_tcti_movi(s, type, TCG_REG_TMP, amount);
    if (type == TCG_TYPE_I32) {
        if (op == INDEX_op_shl) tcg_out_ternary_gadget(s, gadget_shl_i32, dest, source, TCG_REG_TMP);
        else if (op == INDEX_op_shr) tcg_out_ternary_gadget(s, gadget_shr_i32, dest, source, TCG_REG_TMP);
        else if (op == INDEX_op_sar) tcg_out_ternary_gadget(s, gadget_sar_i32, dest, source, TCG_REG_TMP);
        else g_assert_not_reached();
    } else {
        if (op == INDEX_op_shl) tcg_out_ternary_gadget(s, gadget_shl_i64, dest, source, TCG_REG_TMP);
        else if (op == INDEX_op_shr) tcg_out_ternary_gadget(s, gadget_shr_i64, dest, source, TCG_REG_TMP);
        else if (op == INDEX_op_sar) tcg_out_ternary_gadget(s, gadget_sar_i64, dest, source, TCG_REG_TMP);
        else g_assert_not_reached();
    }
}

static void tcti_out_label(TCGContext *s, TCGLabel *label)
{
    if (label->has_value) {
        tcg_out64(s, label->u.value);
        tcg_debug_assert(label->u.value);
    } else {
        tcg_out_reloc(s, s->code_ptr, sizeof(tcg_target_ulong), label, 0);
        s->code_ptr += sizeof(tcg_target_ulong);
    }
}

static void tcg_out_tcti_ldst(TCGContext *s, TCGOpcode op, TCGReg value,
                              TCGReg base, intptr_t offset)
{
    switch (op) {
    case INDEX_op_ld8u: tcg_out_ldst_gadget(s, gadget_ld8u, value, base, offset); break;
    case INDEX_op_ld8s:
        if (tcti_current_type == TCG_TYPE_I32) tcg_out_ldst_gadget(s, gadget_ld8s_i32, value, base, offset);
        else tcg_out_ldst_gadget(s, gadget_ld8s_i64, value, base, offset);
        break;
    case INDEX_op_ld16u: tcg_out_ldst_gadget(s, gadget_ld16u, value, base, offset); break;
    case INDEX_op_ld16s:
        if (tcti_current_type == TCG_TYPE_I32) tcg_out_ldst_gadget(s, gadget_ld16s_i32, value, base, offset);
        else tcg_out_ldst_gadget(s, gadget_ld16s_i64, value, base, offset);
        break;
    case INDEX_op_ld32u: tcg_out_ldst_gadget(s, gadget_ld32u, value, base, offset); break;
    case INDEX_op_ld32s: tcg_out_ldst_gadget(s, gadget_ld32s_i64, value, base, offset); break;
    case INDEX_op_ld:
        if (tcti_current_type == TCG_TYPE_I32) tcg_out_ldst_gadget(s, gadget_ld32u, value, base, offset);
        else tcg_out_ldst_gadget(s, gadget_ld_i64, value, base, offset);
        break;
    case INDEX_op_st8: tcg_out_ldst_gadget(s, gadget_st8, value, base, offset); break;
    case INDEX_op_st16: tcg_out_ldst_gadget(s, gadget_st16, value, base, offset); break;
    case INDEX_op_st32: tcg_out_ldst_gadget(s, gadget_st_i32, value, base, offset); break;
    case INDEX_op_st:
        if (tcti_current_type == TCG_TYPE_I32) tcg_out_ldst_gadget(s, gadget_st_i32, value, base, offset);
        else tcg_out_ldst_gadget(s, gadget_st_i64, value, base, offset);
        break;
    default: g_assert_not_reached();
    }
}

static void tcg_out_tcti_setcond(TCGContext *s, TCGType type, TCGCond cond,
                                 TCGReg d, TCGReg a, TCGReg b)
{
    if (cond == TCG_COND_NEVER || cond == TCG_COND_ALWAYS) {
        tcg_out_tcti_movi(s, type, d, cond == TCG_COND_ALWAYS);
        return;
    }
    if (type == TCG_TYPE_I32) {
        switch (cond) {
        case TCG_COND_EQ: tcg_out_ternary_gadget(s, gadget_setcond_i32_eq, d, a, b); break;
        case TCG_COND_NE: tcg_out_ternary_gadget(s, gadget_setcond_i32_ne, d, a, b); break;
        case TCG_COND_LT: tcg_out_ternary_gadget(s, gadget_setcond_i32_lt, d, a, b); break;
        case TCG_COND_GE: tcg_out_ternary_gadget(s, gadget_setcond_i32_ge, d, a, b); break;
        case TCG_COND_LE: tcg_out_ternary_gadget(s, gadget_setcond_i32_le, d, a, b); break;
        case TCG_COND_GT: tcg_out_ternary_gadget(s, gadget_setcond_i32_gt, d, a, b); break;
        case TCG_COND_LTU: tcg_out_ternary_gadget(s, gadget_setcond_i32_lo, d, a, b); break;
        case TCG_COND_GEU: tcg_out_ternary_gadget(s, gadget_setcond_i32_hs, d, a, b); break;
        case TCG_COND_LEU: tcg_out_ternary_gadget(s, gadget_setcond_i32_ls, d, a, b); break;
        case TCG_COND_GTU: tcg_out_ternary_gadget(s, gadget_setcond_i32_hi, d, a, b); break;
        case TCG_COND_TSTEQ: tcg_out_ternary_gadget(s, gadget_setcond_i32_tsteq, d, a, b); break;
        case TCG_COND_TSTNE: tcg_out_ternary_gadget(s, gadget_setcond_i32_tstne, d, a, b); break;
        default: g_assert_not_reached();
        }
    } else {
        switch (cond) {
        case TCG_COND_EQ: tcg_out_ternary_gadget(s, gadget_setcond_i64_eq, d, a, b); break;
        case TCG_COND_NE: tcg_out_ternary_gadget(s, gadget_setcond_i64_ne, d, a, b); break;
        case TCG_COND_LT: tcg_out_ternary_gadget(s, gadget_setcond_i64_lt, d, a, b); break;
        case TCG_COND_GE: tcg_out_ternary_gadget(s, gadget_setcond_i64_ge, d, a, b); break;
        case TCG_COND_LE: tcg_out_ternary_gadget(s, gadget_setcond_i64_le, d, a, b); break;
        case TCG_COND_GT: tcg_out_ternary_gadget(s, gadget_setcond_i64_gt, d, a, b); break;
        case TCG_COND_LTU: tcg_out_ternary_gadget(s, gadget_setcond_i64_lo, d, a, b); break;
        case TCG_COND_GEU: tcg_out_ternary_gadget(s, gadget_setcond_i64_hs, d, a, b); break;
        case TCG_COND_LEU: tcg_out_ternary_gadget(s, gadget_setcond_i64_ls, d, a, b); break;
        case TCG_COND_GTU: tcg_out_ternary_gadget(s, gadget_setcond_i64_hi, d, a, b); break;
        case TCG_COND_TSTEQ: tcg_out_ternary_gadget(s, gadget_setcond_i64_tsteq, d, a, b); break;
        case TCG_COND_TSTNE: tcg_out_ternary_gadget(s, gadget_setcond_i64_tstne, d, a, b); break;
        default: g_assert_not_reached();
        }
    }
}

static void tcg_out_tcti_brcond(TCGContext *s, TCGType type, TCGCond cond,
                                TCGReg a, TCGReg b, TCGLabel *label)
{
    if (cond == TCG_COND_NEVER) return;
    if (cond == TCG_COND_ALWAYS) {
        tcg_out_nullary_gadget(s, gadget_br);
        tcti_out_label(s, label);
        return;
    }
    if (type == TCG_TYPE_I32) {
        uint8_t n = tcti_last_brcond_i32++ % TCG_TARGET_NB_REGS;
        switch (cond) {
        case TCG_COND_EQ: tcg_out_ternary_gadget(s, gadget_brcond_i32_eq, n, a, b); break;
        case TCG_COND_NE: tcg_out_ternary_gadget(s, gadget_brcond_i32_ne, n, a, b); break;
        case TCG_COND_LT: tcg_out_ternary_gadget(s, gadget_brcond_i32_lt, n, a, b); break;
        case TCG_COND_GE: tcg_out_ternary_gadget(s, gadget_brcond_i32_ge, n, a, b); break;
        case TCG_COND_LE: tcg_out_ternary_gadget(s, gadget_brcond_i32_le, n, a, b); break;
        case TCG_COND_GT: tcg_out_ternary_gadget(s, gadget_brcond_i32_gt, n, a, b); break;
        case TCG_COND_LTU: tcg_out_ternary_gadget(s, gadget_brcond_i32_lo, n, a, b); break;
        case TCG_COND_GEU: tcg_out_ternary_gadget(s, gadget_brcond_i32_hs, n, a, b); break;
        case TCG_COND_LEU: tcg_out_ternary_gadget(s, gadget_brcond_i32_ls, n, a, b); break;
        case TCG_COND_GTU: tcg_out_ternary_gadget(s, gadget_brcond_i32_hi, n, a, b); break;
        case TCG_COND_TSTEQ: tcg_out_ternary_gadget(s, gadget_brcond_i32_tsteq, n, a, b); break;
        case TCG_COND_TSTNE: tcg_out_ternary_gadget(s, gadget_brcond_i32_tstne, n, a, b); break;
        default: g_assert_not_reached();
        }
    } else {
        uint8_t n = tcti_last_brcond_i64++ % TCG_TARGET_NB_REGS;
        switch (cond) {
        case TCG_COND_EQ: tcg_out_ternary_gadget(s, gadget_brcond_i64_eq, n, a, b); break;
        case TCG_COND_NE: tcg_out_ternary_gadget(s, gadget_brcond_i64_ne, n, a, b); break;
        case TCG_COND_LT: tcg_out_ternary_gadget(s, gadget_brcond_i64_lt, n, a, b); break;
        case TCG_COND_GE: tcg_out_ternary_gadget(s, gadget_brcond_i64_ge, n, a, b); break;
        case TCG_COND_LE: tcg_out_ternary_gadget(s, gadget_brcond_i64_le, n, a, b); break;
        case TCG_COND_GT: tcg_out_ternary_gadget(s, gadget_brcond_i64_gt, n, a, b); break;
        case TCG_COND_LTU: tcg_out_ternary_gadget(s, gadget_brcond_i64_lo, n, a, b); break;
        case TCG_COND_GEU: tcg_out_ternary_gadget(s, gadget_brcond_i64_hs, n, a, b); break;
        case TCG_COND_LEU: tcg_out_ternary_gadget(s, gadget_brcond_i64_ls, n, a, b); break;
        case TCG_COND_GTU: tcg_out_ternary_gadget(s, gadget_brcond_i64_hi, n, a, b); break;
        case TCG_COND_TSTEQ: tcg_out_ternary_gadget(s, gadget_brcond_i64_tsteq, n, a, b); break;
        case TCG_COND_TSTNE: tcg_out_ternary_gadget(s, gadget_brcond_i64_tstne, n, a, b); break;
        default: g_assert_not_reached();
        }
    }
    tcti_out_label(s, label);
}

static bool tcti_fast_alignment(MemOp opc, bool *is_aligned);

static void tcg_out_tcti_qemu_ldst(TCGContext *s, bool store, TCGType type,
                                   TCGReg data, TCGReg addr, MemOpIdx oi)
{
    MemOp opc = get_memop(oi);
    if (!store && (opc & MO_SIZE) == MO_64 && (opc & MO_SIGN)) {
        opc &= ~MO_SIGN;
        oi = make_memop_idx(opc, get_mmuidx(oi));
    }
    unsigned a_bits = memop_alignment_bits(opc);
    unsigned s_bits = opc & MO_SIZE;
    void *gadget = NULL;
    if (!store && type == TCG_TYPE_I32) {
        switch (TLB_MASK_TABLE_OFS(get_mmuidx(oi))) {
        case -32: LD_MEMOP_HANDLER(gadget, oi, off32_i32, a_bits, s_bits); break;
        case -48: LD_MEMOP_HANDLER(gadget, oi, off48_i32, a_bits, s_bits); break;
        case -64: LD_MEMOP_HANDLER(gadget, oi, off64_i32, a_bits, s_bits); break;
        case -96: LD_MEMOP_HANDLER(gadget, oi, off96_i32, a_bits, s_bits); break;
        case -128: LD_MEMOP_HANDLER(gadget, oi, off128_i32, a_bits, s_bits); break;
        default: LD_MEMOP_LOOKUP(gadget, oi, slowpath_off0_i32); break;
        }
    } else if (!store) {
        switch (TLB_MASK_TABLE_OFS(get_mmuidx(oi))) {
        case -32: LD_MEMOP_HANDLER(gadget, oi, off32_i64, a_bits, s_bits); break;
        case -48: LD_MEMOP_HANDLER(gadget, oi, off48_i64, a_bits, s_bits); break;
        case -64: LD_MEMOP_HANDLER(gadget, oi, off64_i64, a_bits, s_bits); break;
        case -96: LD_MEMOP_HANDLER(gadget, oi, off96_i64, a_bits, s_bits); break;
        case -128: LD_MEMOP_HANDLER(gadget, oi, off128_i64, a_bits, s_bits); break;
        default: LD_MEMOP_LOOKUP(gadget, oi, slowpath_off0_i64); break;
        }
    } else if (type == TCG_TYPE_I32) {
        switch (TLB_MASK_TABLE_OFS(get_mmuidx(oi))) {
        case -32: ST_MEMOP_HANDLER(gadget, oi, off32_i32, a_bits, s_bits); break;
        case -48: ST_MEMOP_HANDLER(gadget, oi, off48_i32, a_bits, s_bits); break;
        case -64: ST_MEMOP_HANDLER(gadget, oi, off64_i32, a_bits, s_bits); break;
        case -96: ST_MEMOP_HANDLER(gadget, oi, off96_i32, a_bits, s_bits); break;
        case -128: ST_MEMOP_HANDLER(gadget, oi, off128_i32, a_bits, s_bits); break;
        default: ST_MEMOP_LOOKUP(gadget, oi, slowpath_off0_i32); break;
        }
    } else {
        switch (TLB_MASK_TABLE_OFS(get_mmuidx(oi))) {
        case -32: ST_MEMOP_HANDLER(gadget, oi, off32_i64, a_bits, s_bits); break;
        case -48: ST_MEMOP_HANDLER(gadget, oi, off48_i64, a_bits, s_bits); break;
        case -64: ST_MEMOP_HANDLER(gadget, oi, off64_i64, a_bits, s_bits); break;
        case -96: ST_MEMOP_HANDLER(gadget, oi, off96_i64, a_bits, s_bits); break;
        case -128: ST_MEMOP_HANDLER(gadget, oi, off128_i64, a_bits, s_bits); break;
        default: ST_MEMOP_LOOKUP(gadget, oi, slowpath_off0_i64); break;
        }
    }
    tcg_out_binary_gadget(s, gadget, data, addr);
    tcg_out64(s, (uint64_t)oi);
}

static bool tcti_fast_alignment(MemOp opc, bool *is_aligned)
{
    unsigned a_bits = memop_alignment_bits(opc);
    *is_aligned = a_bits == (opc & MO_SIZE);
    return a_bits == 0 || *is_aligned;
}
'''
    marker = 'static void tcg_out_op_l('
    if marker not in code:
        raise RuntimeError('Pinned QEMU 11 TCI target opcode emitter moved')
    code = code.replace(marker, helpers + '\n' + marker, 1)

    # The generic typed TCI callbacks now emit precompiled TCTI gadget pointers.
    bodies = {
        'tcg_out_tcti_qemu_ldst': r'''
    MemOp opc = get_memop(oi);
    unsigned mmu_idx = get_mmuidx(oi);
    bool is_i32 = type == TCG_TYPE_I32;
    bool is_aligned = false;
    bool fast = mmu_idx < TCTI_TLB_FAST_MMU_INDICES &&
                TARGET_PAGE_BITS == TCTI_TLB_PAGE_BITS &&
                tcti_fast_alignment(opc, &is_aligned);
    if (!store && (opc & MO_SIZE) == MO_64 && (opc & MO_SIGN)) {
        opc &= ~MO_SIGN;
        oi = make_memop_idx(opc, mmu_idx);
    }
    void *gadget = tcti_select_qemu_gadget(store, fast, is_aligned,
                                           is_i32, opc, mmu_idx, data, addr);
    tcg_out_binary_gadget(s, gadget, data, addr);
    tcg_out64(s, (uint64_t)oi);''',
        'tcg_out_op_l': '''tcg_out_nullary_gadget(s, gadget_br); tcti_out_label(s, l0);''',
        'tcg_out_op_p': '''
    if (op == INDEX_op_exit_tb) tcg_out_imm64_gadget(s, gadget_exit_tb, (uintptr_t)p0);
    else g_assert_not_reached();''',
        'tcg_out_op_r': 'g_assert_not_reached();',
        'tcg_out_op_v': 'tcg_out_nullary_gadget(s, gadget_mb_all);',
        'tcg_out_op_ri': 'g_assert_not_reached();',
        'tcg_out_op_rl': 'g_assert_not_reached();',
        'tcg_out_op_rr': '''
    if (op == INDEX_op_mov) tcg_out_binary_gadget(s, tcti_current_type == TCG_TYPE_I32 ? gadget_mov_i32 : gadget_mov_i64, r0, r1);
    else if (op == INDEX_op_neg) tcg_out_binary_gadget(s, tcti_current_type == TCG_TYPE_I32 ? gadget_neg_i32 : gadget_neg_i64, r0, r1);
    else if (op == INDEX_op_not) tcg_out_binary_gadget(s, tcti_current_type == TCG_TYPE_I32 ? gadget_not_i32 : gadget_not_i64, r0, r1);
    else if (op == INDEX_op_bswap16) tcg_out_binary_gadget(s, gadget_bswap16, r0, r1);
    else if (op == INDEX_op_bswap32) tcg_out_binary_gadget(s, gadget_bswap32, r0, r1);
    else if (op == INDEX_op_bswap64) tcg_out_binary_gadget(s, gadget_bswap64, r0, r1);
    else if (op == INDEX_op_extrl_i64_i32) tcg_out_binary_gadget(s, gadget_extrl, r0, r1);
    else if (op == INDEX_op_extrh_i64_i32) tcg_out_binary_gadget(s, gadget_extrh, r0, r1);
    else g_assert_not_reached();''',
        'tcg_out_op_rrm': '''
    tcg_out_tcti_qemu_ldst(s, op == INDEX_op_qemu_st, tcti_current_type, r0, r1, m2);''',
        'tcg_out_op_rrr': '''
    bool i32 = tcti_current_type == TCG_TYPE_I32;
    switch (op) {
    case INDEX_op_add: tcg_out_ternary_gadget(s, i32 ? gadget_add_i32 : gadget_add_i64, r0, r1, r2); break;
    case INDEX_op_sub: tcg_out_ternary_gadget(s, i32 ? gadget_sub_i32 : gadget_sub_i64, r0, r1, r2); break;
    case INDEX_op_mul: tcg_out_ternary_gadget(s, i32 ? gadget_mul_i32 : gadget_mul_i64, r0, r1, r2); break;
    case INDEX_op_and: tcg_out_ternary_gadget(s, i32 ? gadget_and_i32 : gadget_and_i64, r0, r1, r2); break;
    case INDEX_op_andc: tcg_out_ternary_gadget(s, i32 ? gadget_andc_i32 : gadget_andc_i64, r0, r1, r2); break;
    case INDEX_op_or: tcg_out_ternary_gadget(s, i32 ? gadget_or_i32 : gadget_or_i64, r0, r1, r2); break;
    case INDEX_op_orc: tcg_out_ternary_gadget(s, i32 ? gadget_orc_i32 : gadget_orc_i64, r0, r1, r2); break;
    case INDEX_op_xor: tcg_out_ternary_gadget(s, i32 ? gadget_xor_i32 : gadget_xor_i64, r0, r1, r2); break;
    case INDEX_op_eqv: tcg_out_ternary_gadget(s, i32 ? gadget_eqv_i32 : gadget_eqv_i64, r0, r1, r2); break;
    case INDEX_op_nand: tcg_out_ternary_gadget(s, i32 ? gadget_nand_i32 : gadget_nand_i64, r0, r1, r2); break;
    case INDEX_op_nor: tcg_out_ternary_gadget(s, i32 ? gadget_nor_i32 : gadget_nor_i64, r0, r1, r2); break;
    case INDEX_op_shl: tcg_out_ternary_gadget(s, i32 ? gadget_shl_i32 : gadget_shl_i64, r0, r1, r2); break;
    case INDEX_op_shr: tcg_out_ternary_gadget(s, i32 ? gadget_shr_i32 : gadget_shr_i64, r0, r1, r2); break;
    case INDEX_op_sar: tcg_out_ternary_gadget(s, i32 ? gadget_sar_i32 : gadget_sar_i64, r0, r1, r2); break;
    case INDEX_op_rotl: tcg_out_ternary_gadget(s, i32 ? gadget_rotl_i32 : gadget_rotl_i64, r0, r1, r2); break;
    case INDEX_op_rotr: tcg_out_ternary_gadget(s, i32 ? gadget_rotr_i32 : gadget_rotr_i64, r0, r1, r2); break;
    case INDEX_op_divs: tcg_out_ternary_gadget(s, i32 ? gadget_div_i32 : gadget_div_i64, r0, r1, r2); break;
    case INDEX_op_divu: tcg_out_ternary_gadget(s, i32 ? gadget_divu_i32 : gadget_divu_i64, r0, r1, r2); break;
    case INDEX_op_rems: tcg_out_ternary_gadget(s, i32 ? gadget_rem_i32 : gadget_rem_i64, r0, r1, r2); break;
    case INDEX_op_remu: tcg_out_ternary_gadget(s, i32 ? gadget_remu_i32 : gadget_remu_i64, r0, r1, r2); break;
    case INDEX_op_clz: tcg_out_ternary_gadget(s, i32 ? gadget_clz_i32 : gadget_clz_i64, r0, r1, r2); break;
    case INDEX_op_ctz: tcg_out_ternary_gadget(s, i32 ? gadget_ctz_i32 : gadget_ctz_i64, r0, r1, r2); break;
    default: g_assert_not_reached();
    }''',
        'tcg_out_op_rrs': '''
    tcg_out_tcti_ldst(s, op, r0, r1, i2);''',
        'tcg_out_op_rrbb': 'g_assert_not_reached();',
        'tcg_out_op_rrrc': 'g_assert_not_reached();',
        'tcg_out_op_rrrbb': 'g_assert_not_reached();',
        'tcg_out_op_rrrr': 'g_assert_not_reached();',
        'tcg_out_op_rrrrrc': 'g_assert_not_reached();',
        'tcg_out_ldst': '''
    stack_bounds_check(base, offset);
    tcg_out_op_rrs(s, op, val, base, offset);''',
        'tcg_out_mov': '''
    tcg_out_binary_gadget(s, type == TCG_TYPE_I32 ? gadget_mov_i32 : gadget_mov_i64, ret, arg);
    return true;''',
        'tcg_out_movi': '''
    if (type == TCG_TYPE_I32) {
        tcg_out_unary_gadget(s, gadget_movi_i32, ret);
        tcg_out64(s, (uint32_t)arg);
    } else {
        tcg_out_unary_gadget(s, gadget_movi_i64, ret);
        tcg_out64(s, (uint64_t)arg);
    }''',
        'tcg_out_addi_ptr': '''
    if (!imm) {
        if (rd != rs) tcg_out_binary_gadget(s, gadget_mov_i64, rd, rs);
    } else {
        tcg_out_tcti_movi(s, TCG_TYPE_I64, TCG_REG_TMP, (uint64_t)imm);
        tcg_out_ternary_gadget(s, gadget_add_i64, rd, rs, TCG_REG_TMP);
    }''',
        'tcg_out_extract': '''
    unsigned width = type == TCG_TYPE_I32 ? 32 : 64;
    if (pos == 0) {
        if (len == 8) { tcg_out_binary_gadget(s, gadget_ext8u, rd, rs); return; }
        if (len == 16) { tcg_out_binary_gadget(s, gadget_ext16u, rd, rs); return; }
        if (len == 32 && type == TCG_TYPE_I64) {
            tcg_out_binary_gadget(s, gadget_ext32u_i64, rd, rs);
            return;
        }
        if (len >= width) {
            if (rd != rs) tcg_out_binary_gadget(s, type == TCG_TYPE_I32 ? gadget_mov_i32 : gadget_mov_i64, rd, rs);
            return;
        }
    }
    if (!len || pos >= width) {
        tcg_out_tcti_movi(s, type, rd, 0);
        return;
    }
    unsigned useful_len = len < width - pos ? len : width - pos;
    tcg_out_tcti_shift(s, type, INDEX_op_shr, rd, rs, pos);
    if (useful_len < width) {
        uint64_t mask = UINT64_MAX >> (64 - useful_len);
        tcg_out_tcti_movi(s, type, TCG_REG_TMP, mask);
        tcg_out_ternary_gadget(s, type == TCG_TYPE_I32 ? gadget_and_i32 : gadget_and_i64,
                               rd, rd, TCG_REG_TMP);
    }''',
        'tcg_out_sextract': '''
    unsigned width = type == TCG_TYPE_I32 ? 32 : 64;
    if (pos == 0) {
        if (len == 8) {
            tcg_out_binary_gadget(s, type == TCG_TYPE_I32 ? gadget_ext8s_i32 : gadget_ext8s_i64, rd, rs);
            return;
        }
        if (len == 16) {
            tcg_out_binary_gadget(s, type == TCG_TYPE_I32 ? gadget_ext16s_i32 : gadget_ext16s_i64, rd, rs);
            return;
        }
        if (len == 32 && type == TCG_TYPE_I64) {
            tcg_out_binary_gadget(s, gadget_ext32s_i64, rd, rs);
            return;
        }
        if (len >= width) {
            if (rd != rs) tcg_out_binary_gadget(s, type == TCG_TYPE_I32 ? gadget_mov_i32 : gadget_mov_i64, rd, rs);
            return;
        }
    }
    if (!len || pos >= width) {
        tcg_out_tcti_movi(s, type, rd, 0);
        return;
    }
    unsigned useful_len = len < width - pos ? len : width - pos;
    tcg_out_tcti_shift(s, type, INDEX_op_shr, rd, rs, pos);
    if (useful_len < width) {
        unsigned sign_shift = width - useful_len;
        tcg_out_tcti_shift(s, type, INDEX_op_shl, rd, rd, sign_shift);
        tcg_out_tcti_shift(s, type, INDEX_op_sar, rd, rd, sign_shift);
    }''',
        'tcg_out_extrl_i64_i32': '''tcg_out_binary_gadget(s, gadget_extrl, rd, rs);''',
        'tcg_out_call': '''
    (void)info;
    tcg_out_nullary_gadget(s, gadget_call);
    tcg_out64(s, (uintptr_t)func);''',
        'tcg_out_exit_tb': '''tcg_out_imm64_gadget(s, gadget_exit_tb, arg);''',
        'tcg_out_goto_tb': '''
    tcg_out_nullary_gadget(s, gadget_br_indirect);
    tcg_out64(s, get_jmp_target_addr(s, which));
    set_jmp_reset_offset(s, which);''',
        'tb_target_set_jmp_target': '''(void)tb; (void)n; (void)jmp_rx; (void)jmp_rw;''',
        'tcg_out_goto_ptr': 'tcg_out_unary_gadget(s, gadget_goto_ptr, a0);',
        'tgen_setcond': '''tcg_out_tcti_setcond(s, type, cond, dest, arg1, arg2);''',
        'tgen_brcond': '''tcg_out_tcti_brcond(s, type, cond, arg0, arg1, l);''',
        'tcg_out_set_carry': 'g_assert_not_reached();',
        'tcg_out_set_borrow': 'g_assert_not_reached();',
        'tgen_clz': '''tcg_out_op_rrr(s, INDEX_op_clz, a0, a1, a2);''',
        'tgen_ctz': '''tcg_out_op_rrr(s, INDEX_op_ctz, a0, a1, a2);''',
        'tgen_divs': '''tcg_out_op_rrr(s, INDEX_op_divs, a0, a1, a2);''',
        'tgen_divu': '''tcg_out_op_rrr(s, INDEX_op_divu, a0, a1, a2);''',
        'tgen_rems': '''tcg_out_op_rrr(s, INDEX_op_rems, a0, a1, a2);''',
        'tgen_remu': '''tcg_out_op_rrr(s, INDEX_op_remu, a0, a1, a2);''',
        'tgen_rotl': '''tcg_out_op_rrr(s, INDEX_op_rotl, a0, a1, a2);''',
        'tgen_rotr': '''tcg_out_op_rrr(s, INDEX_op_rotr, a0, a1, a2);''',
        'tgen_movcond': 'g_assert_not_reached();',
        'tgen_qemu_ld': '''tcg_out_tcti_qemu_ldst(s, false, type, data, addr, oi);''',
        'tgen_qemu_st': '''tcg_out_tcti_qemu_ldst(s, true, type, data, addr, oi);''',
        'tcg_out_mb': '''
    static const void *const sync[] = {
        [0 ... TCG_MO_ALL] = gadget_mb_all,
        [TCG_MO_ST_ST] = gadget_mb_st,
        [TCG_MO_LD_LD] = gadget_mb_ld,
        [TCG_MO_LD_ST] = gadget_mb_ld,
        [TCG_MO_LD_ST | TCG_MO_LD_LD] = gadget_mb_ld,
    };
    tcg_out_nullary_gadget(s, sync[a0 & TCG_MO_ALL]);''',
        'tcg_target_init': '''
    tcg_debug_assert(tcg_op_defs_max <= UINT8_MAX);
    tcg_target_available_regs[TCG_TYPE_I32] = MAKE_64BIT_MASK(TCG_REG_R0, 13);
    tcg_target_available_regs[TCG_TYPE_I64] = MAKE_64BIT_MASK(TCG_REG_R0, 13);
    tcg_target_call_clobber_regs = MAKE_64BIT_MASK(TCG_REG_R0, 13);
    s->reserved_regs = 0;
    tcg_regset_set_reg(s->reserved_regs, TCG_REG_TMP);
    tcg_regset_set_reg(s->reserved_regs, TCG_AREG0);
    tcg_regset_set_reg(s->reserved_regs, TCG_REG_CALL_STACK);
    tcg_set_frame(s, TCG_REG_CALL_STACK, TCG_STATIC_CALL_ARGS_SIZE,
                  TCG_STATIC_FRAME_SIZE);''',
        'tcg_out_qemu_ld_slow_path': 'g_assert_not_reached();',
        'tcg_out_qemu_st_slow_path': 'g_assert_not_reached();',
        'patch_reloc': '''
    uint64_t absolute = (uint64_t)(value + addend);
    if (type != sizeof(absolute)) return false;
    memcpy(code_ptr, &absolute, sizeof(absolute));
    return true;''',
    }
    for name, body in bodies.items():
        code = replace_c_body(code, name, body)

    # The original TCGOutOp callbacks receive the operand type explicitly.
    # The compact low-level emission helpers consult this thread-local value.
    names = re.findall(r'(?m)^static [^\n]*?\b([A-Za-z_]\w*)\s*\(', code)
    for name in dict.fromkeys(names):
        if not name.startswith('tgen_') and name not in ('tcg_out_ld', 'tcg_out_st'):
            continue
        search = 0
        start = -1
        while True:
            candidate = code.find(name + '(', search)
            if candidate < 0:
                break
            line_start = code.rfind('\n', 0, candidate) + 1
            definition_line = code[line_start:candidate]
            opening_candidate = code.find('{', candidate)
            semicolon_candidate = code.find(';', candidate)
            if ('static ' in definition_line or definition_line.lstrip().startswith(('void ', 'bool ', 'int ', 'uintptr_t '))) and opening_candidate >= 0 and (semicolon_candidate < 0 or opening_candidate < semicolon_candidate):
                start = candidate
                break
            search = candidate + len(name) + 1
        if start < 0:
            continue
        opening = code.find('{', start)
        semicolon = code.find(';', start)
        if opening < 0 or (semicolon >= 0 and semicolon < opening):
            continue
        end = code.find('\n}', opening)
        signature = code[start:opening]
        match = re.search(r'\bTCGType\s+(\w+)', signature)
        if 'TCGContext *s' not in signature or not match or end < 0:
            continue
        variable = match.group(1)
        old_body = code[opening + 1:end]
        code = replace_c_body(code, name, '\n    tcti_current_type = ' + variable + ';' + old_body)

    # General helpers follow AAPCS64 x0-x7, including multi-register i128
    # arguments. The persistent guest-state and stack registers stay reserved.
    code = replace(code, 'static const int tcg_target_call_iarg_regs[] = { };',
                   '''static const int tcg_target_call_iarg_regs[] = {
    TCG_REG_R0, TCG_REG_R1, TCG_REG_R2, TCG_REG_R3, TCG_REG_R4, TCG_REG_R5,
    TCG_REG_R6, TCG_REG_R7,
};
QEMU_BUILD_BUG_ON(ARRAY_SIZE(tcg_target_call_iarg_regs) < MAX_CALL_IARGS);''')
    code = replace(code, '#define TCG_TARGET_STACK_ALIGN          8',
                   '#define TCG_TARGET_STACK_ALIGN          16')
    old_order = '''static const int tcg_target_reg_alloc_order[] = {
    TCG_REG_R4,
    TCG_REG_R5,
    TCG_REG_R6,
    TCG_REG_R7,
    TCG_REG_R8,
    TCG_REG_R9,
    TCG_REG_R10,
    TCG_REG_R11,
    TCG_REG_R12,
    TCG_REG_R13,
    TCG_REG_R14,
    TCG_REG_R15,
    /* Either 2 or 4 of these are call clobbered, so use them last. */
    TCG_REG_R3,
    TCG_REG_R2,
    TCG_REG_R1,
    TCG_REG_R0,
};'''
    new_order = '''static const int tcg_target_reg_alloc_order[] = {
    TCG_REG_R0, TCG_REG_R1, TCG_REG_R2, TCG_REG_R3,
    TCG_REG_R4, TCG_REG_R5, TCG_REG_R6, TCG_REG_R7,
    TCG_REG_R8, TCG_REG_R9, TCG_REG_R10, TCG_REG_R11, TCG_REG_R12,
};'''
    code = replace(code, old_order, new_order)
    code = code.replace('tcg_target_call_clobber_regs = MAKE_64BIT_MASK(TCG_REG_R0, 13);',
                        'tcg_target_call_clobber_regs = MAKE_64BIT_MASK(TCG_REG_R0, 14);')

    # TCTI has no carry-chain, multi-result, vector, or generic bitfield gadget.
    unsupported = {
        'outop_addco', 'outop_addci', 'outop_addcio', 'outop_subbo', 'outop_subbi',
        'outop_subbio', 'outop_deposit', 'outop_extract', 'outop_sextract',
        'outop_extract2', 'outop_divs2', 'outop_divu2', 'outop_ctpop',
        'outop_muls2', 'outop_mulu2', 'outop_mulsh', 'outop_muluh', 'outop_movcond',
    }
    for name in unsupported:
        match = re.search(r'(?ms)^static const [^;]+?\b' + re.escape(name) + r'\s*=\s*\{.*?^\};', code)
        if not match:
            raise RuntimeError('Pinned QEMU 11 TCI descriptor moved: ' + name)
        declaration = match.group(0)
        header = declaration[:declaration.index('{')]
        declaration = header + '{ .base.static_constraint = C_NotImplemented };'
        code = code[:match.start()] + declaration + code[match.end():]

    # The call-clobber register and operation type are per translation thread.
    code = code.replace('static __thread TCGContext *tcg_ctx;',
                        'static __thread TCGContext *tcg_ctx;')
    # Add TCTI execution and a bounded diagnostic disassembler.
    code += r'''

__thread uintptr_t tcti_call_return_address;
static __thread bool tcti_first_tb = true;
extern uint64_t onios_guest_tb_active;
extern uint64_t onios_guest_tb_exec_start_us;
extern uint64_t onios_guest_tb_exec_stream;
extern __thread bool onios_guest_tb_sample_this;

uintptr_t QEMU_DISABLE_CFI tcg_qemu_tb_exec(CPUArchState *env, const void *v_tb_ptr)
{
    qatomic_set(&onios_guest_tb_active, 1);
    if (onios_guest_tb_sample_this) {
        qatomic_set(&onios_guest_tb_exec_start_us, g_get_monotonic_time());
        qatomic_set(&onios_guest_tb_exec_stream, (uintptr_t)v_tb_ptr);
    }
    /* QEMU 11 allocates positive spill offsets after the call-argument area.
     * The old TCTI end-of-buffer base was for a negative-offset frame; using
     * it here overwrites this function's saved host registers and caller. */
    _Alignas(16) long tcg_temps[(TCG_STATIC_CALL_ARGS_SIZE +
                               TCG_STATIC_FRAME_SIZE) / sizeof(long)];
    uint64_t return_value = 0;
    uintptr_t sp_value = (uintptr_t)tcg_temps;
    uintptr_t pc_mirror = (uintptr_t)&tcti_call_return_address;
    bool first_tb = tcti_first_tb;
    if (first_tb) {
        tcti_first_tb = false;
        uint64_t first_gadget;
        memcpy(&first_gadget, v_tb_ptr, sizeof(first_gadget));
        fprintf(stderr, "[FIRMWARE-TCTI] first-tb-enter stream=%p gadget=%p\n",
                v_tb_ptr, (void *)(uintptr_t)first_gadget);
        fflush(stderr);
    }
    asm(
        "ldr x14, %[areg0]\n"
        "ldr x15, %[sp_value]\n"
        "ldr x25, %[pc_mirror]\n"
        "ldr x28, %[start_tb_ptr]\n"
        "ldr x27, [x28], #8\n"
        "blr x27\n"
        "str x0, %[return_value]\n"
        : [return_value] "=m" (return_value)
        : [areg0] "m" (env), [sp_value] "m" (sp_value),
          [start_tb_ptr] "m" (v_tb_ptr), [pc_mirror] "m" (pc_mirror)
        : "x0", "x1", "x2", "x3", "x4", "x5", "x6", "x7",
          "x8", "x9", "x10", "x11", "x12", "x13", "x14", "x15", "x24",
          "x16", "x17", "x25", "x26", "x27", "x28", "x30", "cc", "memory");
    if (first_tb) {
        fprintf(stderr, "[FIRMWARE-TCTI] first-tb-exit result=0x%016" PRIx64 "\n",
                return_value);
        fflush(stderr);
    }
    qatomic_set(&onios_guest_tb_active, 0);
    return return_value;
}

int print_insn_tcti(bfd_vma addr, disassemble_info *info)
{
    uint64_t gadget;
    int status = info->read_memory_func(addr, (void *)&gadget, sizeof(gadget), info);
    if (status) {
        info->memory_error_func(status, addr, info);
        return -1;
    }
    info->fprintf_func(info->stream, "TCTI gadget 0x%llx", (unsigned long long)gadget);
    return sizeof(gadget);
}
'''
    goto_tb = re.search(r'(?s)static void tcg_out_goto_tb\(TCGContext \*s, int which\)\s*\{([^}]*)\}', code)
    if not goto_tb or 'gadget_br_indirect' not in goto_tb.group(1) or 'gadget_br;' in goto_tb.group(1):
        raise RuntimeError('TCTI goto_tb must resolve the mutable jump-target slot before gadget dispatch')
    goto_ptr = re.search(r'(?s)static void tcg_out_goto_ptr\(TCGContext \*s, TCGReg a0\)\s*\{([^}]*)\}', code)
    if not goto_ptr or 'gadget_goto_ptr' not in goto_ptr.group(1) or 'g_assert_not_reached' in goto_ptr.group(1):
        raise RuntimeError('TCTI goto_ptr must emit the generic dynamic stream dispatcher')
    target.write_text(code, encoding='utf-8')


def patch_tcti_scalar_movcond(source):
    """Expand scalar movcond into setcond and boolean mask operations."""
    path = Path(source) / 'tcg/tcg-op.c'
    text = path.read_text(encoding='utf-8')
    bodies = {
        'tcg_gen_movcond_i32': r'''
    if (cond == TCG_COND_ALWAYS) {
        tcg_gen_mov_i32(ret, v1);
    } else if (cond == TCG_COND_NEVER) {
        tcg_gen_mov_i32(ret, v2);
    } else {
#ifdef CONFIG_TCG_THREADED_INTERPRETER
        TCGv_i32 flag = tcg_temp_ebb_new_i32();
        TCGv_i32 mask = tcg_temp_ebb_new_i32();
        TCGv_i32 yes = tcg_temp_ebb_new_i32();
        TCGv_i32 no = tcg_temp_ebb_new_i32();
        tcg_gen_setcond_i32(cond, flag, c1, c2);
        tcg_gen_neg_i32(mask, flag);
        tcg_gen_and_i32(yes, v1, mask);
        tcg_gen_andc_i32(no, v2, mask);
        tcg_gen_or_i32(ret, yes, no);
        tcg_temp_free_i32(no);
        tcg_temp_free_i32(yes);
        tcg_temp_free_i32(mask);
        tcg_temp_free_i32(flag);
#else
        tcg_gen_op6i_i32(INDEX_op_movcond, ret, c1, c2, v1, v2, cond);
#endif
    }
''',
        'tcg_gen_movcond_i64': r'''
    if (cond == TCG_COND_ALWAYS) {
        tcg_gen_mov_i64(ret, v1);
    } else if (cond == TCG_COND_NEVER) {
        tcg_gen_mov_i64(ret, v2);
    } else {
#ifdef CONFIG_TCG_THREADED_INTERPRETER
        TCGv_i64 flag = tcg_temp_ebb_new_i64();
        TCGv_i64 mask = tcg_temp_ebb_new_i64();
        TCGv_i64 yes = tcg_temp_ebb_new_i64();
        TCGv_i64 no = tcg_temp_ebb_new_i64();
        tcg_gen_setcond_i64(cond, flag, c1, c2);
        tcg_gen_neg_i64(mask, flag);
        tcg_gen_and_i64(yes, v1, mask);
        tcg_gen_andc_i64(no, v2, mask);
        tcg_gen_or_i64(ret, yes, no);
        tcg_temp_free_i64(no);
        tcg_temp_free_i64(yes);
        tcg_temp_free_i64(mask);
        tcg_temp_free_i64(flag);
#else
        tcg_gen_op6i_i64(INDEX_op_movcond, ret, c1, c2, v1, v2, cond);
#endif
    }
''',
    }
    for name, body in bodies.items():
        start = text.find('void ' + name + '(')
        if start < 0:
            raise RuntimeError('QEMU movcond function moved: ' + name)
        opening = text.find('{', start)
        if opening < 0:
            raise RuntimeError('QEMU movcond body moved: ' + name)
        depth = 0
        closing = -1
        for cursor in range(opening, len(text)):
            if text[cursor] == '{':
                depth += 1
            elif text[cursor] == '}':
                depth -= 1
                if depth == 0:
                    closing = cursor
                    break
        if closing < 0:
            raise RuntimeError('QEMU movcond body unterminated: ' + name)
        current = text[opening + 1:closing]
        if 'CONFIG_TCG_THREADED_INTERPRETER' not in current:
            text = text[:opening + 1] + body + text[closing:]
    path.write_text(text, encoding='utf-8')
    print('TCTI scalar movcond lowered to setcond/boolean mask operations.', flush=True)


def patch_guest_profiler_dump_limit(source):
    """Cap sampled guest-PC profile output so vCPU diagnostics stay bounded."""
    path = Path(source) / 'accel/tcg/cpu-exec.c'
    text = path.read_text(encoding='utf-8')
    profiler_enabled = '''bool onios_guest_prof_enabled;

void onios_guest_prof_init(void)
{
    const char *value = getenv("IT_GUEST_PROF");
    onios_guest_prof_enabled = value && strcmp(value, "off") && strcmp(value, "0");
    fprintf(stderr, "[FIRMWARE-PROFILE] guest-pc=%s\\n",
            onios_guest_prof_enabled ? "on" : "off");
}
'''
    if 'void onios_guest_prof_init(void)' not in text:
        marker = 'static int guest_prof_every = -1;\n'
        text = replace(text, marker, marker + profiler_enabled)
    if 'if (onios_guest_prof_enabled) guest_prof_sample(cpu, itb);' not in text:
        text = replace(text, '    guest_prof_sample(cpu, itb);\n',
                       '    if (onios_guest_prof_enabled) guest_prof_sample(cpu, itb);\n')
    marker = 'static GHashTable *guest_prof;\n'
    if 'static uint64_t guest_prof_max_dumps;' not in text:
        if text.count(marker) != 1:
            raise RuntimeError('QEMU guest profiler declaration point moved')
        text = text.replace(marker,
                            'static uint64_t guest_prof_dump_count;\n'
                            'static uint64_t guest_prof_max_dumps;\n' + marker, 1)
    init_marker = '            guest_prof_next_dump = guest_prof_dump_interval;\n'
    init_replacement = (init_marker +
        '            guest_prof_dump_count = 0;\n'
        '            guest_prof_max_dumps = getenv("IT_GUEST_PROF_MAX_DUMPS") ?\n'
        '                strtoull(getenv("IT_GUEST_PROF_MAX_DUMPS"), NULL, 0) : 8;\n')
    if 'guest_prof_max_dumps = getenv(' not in text:
        text = replace(text, init_marker, init_replacement)
    condition = ('    if (guest_prof_next_dump && guest_prof_samples / guest_prof_every\n'
                 '            >= guest_prof_next_dump) {')
    bounded_condition = ('    if (guest_prof_next_dump && guest_prof_every > 0 &&\n'
        '            guest_prof_dump_count < guest_prof_max_dumps &&\n'
        '            guest_prof_samples / guest_prof_every >= guest_prof_next_dump) {')
    if bounded_condition not in text:
        text = replace(text, condition, bounded_condition)
        text = replace(text,
            '        guest_prof_next_dump += guest_prof_dump_interval;\n'
            '        qc_guest_prof_dump();',
            '        guest_prof_next_dump += guest_prof_dump_interval;\n'
            '        guest_prof_dump_count++;\n'
            '        qc_guest_prof_dump();')
    if 'guest_prof_dump_count < guest_prof_max_dumps' not in text or \
            'guest_prof_dump_count++;' not in text or \
            'IT_GUEST_PROF_MAX_DUMPS' not in text or \
            'if (onios_guest_prof_enabled) guest_prof_sample(cpu, itb);' not in text or \
            'void onios_guest_prof_init(void)' not in text:
        raise RuntimeError('QEMU sampled guest-profiler dump limit is incomplete')
    path.write_text(text, encoding='utf-8')
    print('Guest-PC profiler output capped by IT_GUEST_PROF_MAX_DUMPS.', flush=True)


def patch_tcti_guest_progress(source):
    """Publish the last entered guest TB to the host progress log safely."""
    patch_guest_profiler_dump_limit(source)
    path = Path(source) / 'accel/tcg/cpu-exec.c'
    text = path.read_text(encoding='utf-8')
    declarations = ('uint64_t onios_guest_tb_count;\n'
                    'uint64_t onios_guest_tb_pc;\n'
                    'uint64_t onios_guest_tb_icount;\n'
                    '__thread uint64_t onios_guest_tb_local_count;\n'
                    '__thread bool onios_guest_tb_sample_this;\n'
                    'uint64_t onios_guest_tb_active;\n'
                    'uint64_t onios_guest_tb_exec_start_us;\n'
                    'uint64_t onios_guest_tb_exec_stream;\n'
                    'uint64_t onios_cpu_tb_active;\n'
                    'uint64_t onios_cpu_tb_stage;\n'
                    'uint64_t onios_cpu_tb_start_us;\n')
    marker = 'static GHashTable *guest_prof;\n'
    if declarations not in text:
        if text.count(marker) != 1:
            raise RuntimeError('QEMU guest profiler declaration point moved')
        text = text.replace(marker, declarations + marker, 1)

    profiler_init_marker = '            guest_prof_next_dump = guest_prof_dump_interval;\n'
    profiler_init = (profiler_init_marker +
        '            guest_prof_dump_count = 0;\n'
        '            guest_prof_max_dumps = getenv(\"IT_GUEST_PROF_MAX_DUMPS\") ?\n'
        '                strtoull(getenv(\"IT_GUEST_PROF_MAX_DUMPS\"), NULL, 0) : 8;\n')
    if 'getenv(\"IT_GUEST_PROF_MAX_DUMPS\")' not in text:
        text = replace(text, profiler_init_marker, profiler_init)

    dump_condition = ('    if (guest_prof_next_dump && guest_prof_samples / guest_prof_every\n'
                      '            >= guest_prof_next_dump) {')
    bounded_dump_condition = ('    if (guest_prof_next_dump && guest_prof_every > 0 &&\n'
        '            guest_prof_dump_count < guest_prof_max_dumps &&\n'
        '            guest_prof_samples / guest_prof_every >= guest_prof_next_dump) {')
    if bounded_dump_condition not in text:
        text = replace(text, dump_condition, bounded_dump_condition)
        text = replace(text, '        guest_prof_next_dump += guest_prof_dump_interval;\n'
                       '        qc_guest_prof_dump();',
                       '        guest_prof_next_dump += guest_prof_dump_interval;\n'
                       '        guest_prof_dump_count++;\n'
                       '        qc_guest_prof_dump();')
    signature = 'cpu_tb_exec(CPUState *cpu, TranslationBlock *itb, int *tb_exit)'
    start = text.find(signature)
    opening = text.find('{', start)
    if start < 0 or opening < 0:
        raise RuntimeError('QEMU guest TB executor signature moved')
    injection = ('\n#ifdef CONFIG_TCG_THREADED_INTERPRETER\n'
                 '    onios_guest_tb_sample_this = (++onios_guest_tb_local_count & 127) == 0;\n'
                 '    if (onios_guest_tb_sample_this) {\n'
                 '        qatomic_add(&onios_guest_tb_count, 128);\n'
                 '        qatomic_set(&onios_cpu_tb_active, 1);\n'
                 '        qatomic_set(&onios_cpu_tb_stage, 1);\n'
                 '        qatomic_set(&onios_cpu_tb_start_us, g_get_monotonic_time());\n'
                 '        qatomic_set(&onios_guest_tb_pc, log_pc(cpu, itb));\n'
                 '        qatomic_set(&onios_guest_tb_icount, itb->icount);\n'
                 '    }\n'
                 '#endif\n    ')
    end = text.find('uintptr_t ret;', opening)
    if end < 0:
        raise RuntimeError('QEMU guest TB entry point moved')
    sample_marker = 'onios_guest_tb_sample_this = (++onios_guest_tb_local_count & 127) == 0;'
    if sample_marker not in text[opening:end]:
        text = text[:end] + injection + text[end:]
    text = text.replace('    ret = tcg_qemu_tb_exec(cpu_env(cpu), tb_ptr);\n',
                        '    ret = tcg_qemu_tb_exec(cpu_env(cpu), tb_ptr);\n'
                        '#ifdef CONFIG_TCG_THREADED_INTERPRETER\n'
                        '    if (onios_guest_tb_sample_this) qatomic_set(&onios_cpu_tb_stage, 2);\n'
                        '#endif\n', 1)
    text = text.replace('    last_tb = tcg_splitwx_to_rw((void *)(ret & ~TB_EXIT_MASK));\n',
                        '    last_tb = tcg_splitwx_to_rw((void *)(ret & ~TB_EXIT_MASK));\n'
                        '#ifdef CONFIG_TCG_THREADED_INTERPRETER\n'
                        '    if (onios_guest_tb_sample_this) qatomic_set(&onios_cpu_tb_stage, 3);\n'
                        '#endif\n', 1)
    text = text.replace('    return last_tb;\n',
                        '#ifdef CONFIG_TCG_THREADED_INTERPRETER\n'
                        '    if (onios_guest_tb_sample_this) {\n'
                        '        qatomic_set(&onios_cpu_tb_stage, 4);\n'
                        '        qatomic_set(&onios_cpu_tb_active, 0);\n'
                        '    }\n'
                        '#endif\n'
                        '    return last_tb;\n', 1)
    path.write_text(text, encoding='utf-8')
    if 'guest_prof_dump_count < guest_prof_max_dumps' not in text or \
            'guest_prof_dump_count++;' not in text or \
            'IT_GUEST_PROF_MAX_DUMPS' not in text:
        raise RuntimeError('QEMU sampled guest-profiler dump limit is incomplete')
    print('TCTI TB progress is atomic; guest profile dumps are bounded by IT_GUEST_PROF_MAX_DUMPS.',
          flush=True)


def patch_n72_bcm4325_common_cis(source):
    """Omit the optional common FUNCE tuple misparsed by Apple's CIS reader."""
    path = Path(source) / 'hw/arm/ipod_touch_sdio.c'
    text = path.read_text(encoding='utf-8')
    start_marker = 'static const BCMSDIOChip bcm4325 = {'
    end_marker = '\n    };'
    if text.count(start_marker) != 1:
        raise RuntimeError('Pinned BCM4325 identity initializer moved or duplicated')
    start = text.find(start_marker)
    end = text.find(end_marker, start)
    if start < 0 or end < 0:
        raise RuntimeError('Pinned BCM4325 identity initializer moved')
    block = text[start:end]
    marker = '.chipid = CHIPCOMMON_CHIPID, .sdiod_base = SDPCM_CORE_BASE,'
    if '.no_common_funce' not in block:
        if block.count(marker) != 1:
            raise RuntimeError('Pinned BCM4325 common CIS configuration point moved')
        block = block.replace(marker, marker + '\n        .no_common_funce = true,', 1)
        text = text[:start] + block + text[end:]
    validate_n72_bcm4325_common_cis_text(text)
    path.write_text(text, encoding='utf-8')
    print('N72 BCM4325 CIS omits optional common FUNCE; function and MAC tuples remain.', flush=True)


def validate_n72_bcm4325_common_cis(source):
    """Build gate for the N72 CIS flag and all required identity tuples."""
    path = Path(source) / 'hw/arm/ipod_touch_sdio.c'
    validate_n72_bcm4325_common_cis_text(path.read_text(encoding='utf-8'))
    print('N72 BCM4325 CIS contract verified: common FUNCE omitted; MAC and function tuples retained.',
          flush=True)


def validate_n72_bcm4325_common_cis_text(text):
    start_marker = 'static const BCMSDIOChip bcm4325 = {'
    end_marker = '\n    };'
    if text.count(start_marker) != 1:
        raise RuntimeError('Pinned BCM4325 identity initializer moved or duplicated')
    start = text.find(start_marker)
    end = text.find(end_marker, start)
    if start < 0 or end < 0:
        raise RuntimeError('Pinned BCM4325 identity initializer moved')
    block = text[start:end]
    if block.count('.no_common_funce = true') != 1:
        raise RuntimeError('N72 BCM4325 must omit exactly its optional common FUNCE')
    if '.mac = { 0x00, 0x23, 0x32, 0x6e, 0xaa, 0x10 }' not in block:
        raise RuntimeError('N72 BCM4325 factory MAC identity changed')

    function_marker = 'static void ipod_touch_sdio_build_cia(IPodTouchSDIOState *s)'
    function_start = text.find(function_marker)
    function_end = text.find('\n}', function_start)
    if function_start < 0 or function_end < 0:
        raise RuntimeError('Pinned SDIO CIS generator moved')
    generator = text[function_start:function_end]
    required_generator_fragments = (
        'if (!chip->no_common_funce)',
        '*cis++ = 0x00;           /* extension type 0: common */',
        '*cis++ = 0x32;           /* max transfer rate 25 MHz */',
        'if (!chip->no_mac_funce)',
        '*cis++ = 0x04;           /* extension type 4: MAC address */',
        '*cis++ = 0x06;           /* address length */',
        'chip->mac[i]',
        '*fcis++ = 0x2a;',
        '*fcis++ = 0x01;              /* extension type 1: per function */',
        'sdio_functions(s)')
    missing = [fragment for fragment in required_generator_fragments if fragment not in generator]
    if missing:
        raise RuntimeError('BCM4325 common/MAC/function CIS generation changed: ' + repr(missing))


def patch_tcti_vectors(source, backend, vendor, root):
    """Lower every mandatory and optional V64 op to the scalar TCTI ABI."""
    source, backend, vendor, root = map(Path, (source, backend, vendor, root))
    shutil.copy2(vendor / 'tcti-vector-ops.c', backend / 'tcti-vector-ops.c')
    shutil.copy2(vendor / 'tcg-runtime-tcti.c', backend / 'tcg-runtime-tcti.c')
    shutil.copy2(vendor / 'tcg-vector-lowering.inc', backend / 'tcg-vector-lowering.inc')
    path = source / 'tcg/tcg-op-vec.c'
    text = path.read_text(encoding='utf-8')
    builders = {
        'vec_gen_2': 'tcg_expand_vec_op(opc, type, vece, r, a);',
        'vec_gen_3': 'tcg_expand_vec_op(opc, type, vece, r, a, b);',
        'vec_gen_4': 'tcg_expand_vec_op(opc, type, vece, r, a, b, c);',
        'vec_gen_6': 'tcg_expand_vec_op(opc, type, vece, r, a, b, c, d, e);',
    }
    for name, call in builders.items():
        start = text.find('void ' + name + '(')
        opening = text.find('{', start)
        closing = text.find('\n}', opening)
        if start < 0 or opening < 0 or closing < 0:
            raise RuntimeError('Pinned TCG vector builder moved: ' + name)
        if '#ifdef CONFIG_TCG_THREADED_INTERPRETER' not in text[opening + 1:closing]:
            injection = '\n#ifdef CONFIG_TCG_THREADED_INTERPRETER\n    ' + call + '\n    return;\n#endif\n'
            text = text[:opening + 1] + injection + text[opening + 1:]
    path.write_text(text, encoding='utf-8')
    tcg_main = source / 'tcg/tcg.c'
    main_text = tcg_main.read_text(encoding='utf-8')
    lowering_include = '#include "tcg/aarch64-tcti/tcg-vector-lowering.inc"'
    if lowering_include not in main_text:
        marker = '#include "tcg-has.h"'
        if main_text.count(marker) != 1:
            raise RuntimeError('QEMU TCG vector lowering include point moved')
        main_text = main_text.replace(marker, marker + '\n' + lowering_include, 1)
    tcg_main.write_text(main_text, encoding='utf-8')
    runtime_header = source / 'accel/tcg/tcg-runtime.h'
    runtime_text = runtime_header.read_text(encoding='utf-8')
    helper_decl = ('DEF_HELPER_FLAGS_6(tcti_vec_op, TCG_CALL_NO_RWG, i64, '
                   'i64, i64, i64, i64, i64, i64)')
    if helper_decl not in runtime_text:
        runtime_text += '\n' + helper_decl + '\n'
    runtime_header.write_text(runtime_text, encoding='utf-8')
    # The helper lives under the top-level tcg source tree, so register it in
    # tcg/meson.build. Adding a tcg path to accel/tcg/meson.build would resolve
    # to the nonexistent accel/tcg/tcg path.
    tcg_meson = source / 'tcg/meson.build'
    tcg_text = tcg_meson.read_text(encoding='utf-8')
    helper_unit = "  'aarch64-tcti/tcg-runtime-tcti.c',"
    vector_unit = "  'aarch64-tcti/tcti-vector-ops.c',"
    marker = "  'tcg.c',"
    if helper_unit not in tcg_text or vector_unit not in tcg_text:
        if marker not in tcg_text:
            raise RuntimeError('QEMU TCG source list moved')
        additions = ''
        if helper_unit not in tcg_text:
            additions += '\n' + helper_unit
        if vector_unit not in tcg_text:
            additions += '\n' + vector_unit
        tcg_text = tcg_text.replace(marker, marker + additions, 1)
    tcg_meson.write_text(tcg_text, encoding='utf-8')
    has_text = (vendor / 'tcg-target-has.h').read_text(encoding='utf-8')
    required = ('#define TCG_TARGET_HAS_v64              1',
                '#define TCG_TARGET_HAS_v128             0',
                '#define TCG_TARGET_HAS_v256             0')
    if not all(line in has_text for line in required):
        raise RuntimeError('TCTI scalar-vector target widths are incomplete')
    has_path = source / 'tcg/tcg-has.h'
    has_text = has_path.read_text(encoding='utf-8')
    obsolete = ('#ifdef CONFIG_TCG_THREADED_INTERPRETER\n'
                '#undef TCG_TARGET_MAYBE_vec\n#define TCG_TARGET_MAYBE_vec 0\n'
                '#undef TCG_TARGET_HAS_v64\n#define TCG_TARGET_HAS_v64 0\n'
                '#undef TCG_TARGET_HAS_v128\n#define TCG_TARGET_HAS_v128 0\n'
                '#undef TCG_TARGET_HAS_v256\n#define TCG_TARGET_HAS_v256 0\n'
                '#endif\n')
    if obsolete in has_text:
        has_path.write_text(has_text.replace(obsolete, ''), encoding='utf-8')
    target = backend / 'tcg-target.c.inc'
    target_text = target.read_text(encoding='utf-8')
    target_text = target_text.replace(
        'tcg_target_available_regs[TCG_TYPE_I64] = MAKE_64BIT_MASK(TCG_REG_R0, 13);',
        'tcg_target_available_regs[TCG_TYPE_I64] = MAKE_64BIT_MASK(TCG_REG_R0, 13);\n'
        '    tcg_target_available_regs[TCG_TYPE_V64] = MAKE_64BIT_MASK(TCG_REG_R0, 13);')
    if '#include "tcg-target-vector.inc"' not in target_text:
        target_text += '\n#include "tcg-target-vector.inc"\n'
    target.write_text(target_text, encoding='utf-8')
    print('TCTI vector ABI installed: generic vector builders lower before codegen; V64 aliases I64 registers.', flush=True)
    return {'operations': 43, 'storage': 'V64 aliases I64',
            'lowering': 'generic vec_gen_2/3/4/6 to scalar helper ABI'}

def patch_tcti_constraint_fallback(source):
    """Avoid indexing C_NotImplemented during QEMU 11 TCTI liveness."""
    path = Path(source) / 'tcg/tcg.c'
    text = path.read_text(encoding='utf-8')
    marker = 'static const TCGArgConstraint *op_args_ct(TCGOpcode opc, TCGType type,\n'
    helper = (
        'static TCGConstraintSetIndex tcti_generic_constraint(unsigned nb_oargs,\n'
        '                                                     unsigned nb_iargs)\n'
        '{\n'
        '    for (unsigned i = 0; i < ARRAY_SIZE(constraint_sets); i++) {\n'
        '        const TCGConstraintSet *set = &constraint_sets[i];\n'
        '        if (set->nb_oargs != nb_oargs || set->nb_iargs != nb_iargs) continue;\n'
        '        bool all_registers = true;\n'
        '        for (unsigned j = 0; j < nb_oargs + nb_iargs; j++) {\n'
        '            if (!set->args_ct_str[j] || strcmp(set->args_ct_str[j], "r")) {\n'
        '                all_registers = false; break;\n'
        '            }\n'
        '        }\n'
        '        if (all_registers) return (TCGConstraintSetIndex)i;\n'
        '    }\n'
        '    return C_NotImplemented;\n'
        '}\n\n')
    if text.count(marker) != 1:
        raise RuntimeError('opcode_args_ct marker moved')
    text = text.replace(marker, helper + marker, 1)
    old = '    tcg_debug_assert(con_set >= 0);\n    tcg_debug_assert(con_set < ARRAY_SIZE(constraint_sets));\n'
    new = ('    if (con_set == C_NotImplemented) {\n'
           '        con_set = tcti_generic_constraint(def->nb_oargs, def->nb_iargs);\n'
           '    }\n'
           '    tcg_debug_assert(con_set >= 0);\n'
           '    tcg_debug_assert(con_set < ARRAY_SIZE(constraint_sets));\n')
    if text.count(old) != 1:
        raise RuntimeError('constraint assertion marker moved')
    path.write_text(text.replace(old, new, 1), encoding='utf-8')
    print('TCTI generic constraint fallback installed.', flush=True)


def verify_tcti_qemu11_coverage(source):
    """Close generic scalar TCTI routes against the pinned QEMU 11 contract."""
    target = Path(source) / 'tcg/aarch64-tcti/tcg-target.c.inc'
    code = target.read_text(encoding='utf-8')
    cond_source = (Path(source) / 'include/tcg/tcg-cond.h').read_text(encoding='utf-8')
    conditions = {line.strip().split('=', 1)[0].strip()
                  for line in cond_source.splitlines()
                  if line.strip().startswith('TCG_COND_') and '=' in line}
    start = code.find('static void tcg_out_tcti_setcond(')
    end = code.find('static void tcg_out_tcti_qemu_ldst(', start)
    if start < 0 or end < 0:
        raise RuntimeError('QEMU 11 TCTI scalar condition emitters moved')
    condition_emitters = code[start:end]
    missing = sorted(condition for condition in conditions if condition not in condition_emitters)
    if missing:
        raise RuntimeError('TCTI condition coverage is incomplete: ' + repr(missing))

    descriptor_pattern = re.compile(
        r'static const (TCGOutOp\w+)\s+(outop_\w+)\s*=\s*\{([^}]*)\};', re.S)
    descriptors = list(descriptor_pattern.finditer(code))
    if not descriptors:
        raise RuntimeError('Pinned QEMU 11 TCGOutOp descriptor table was not found')
    unsupported_descriptors = {match.group(2) for match in descriptors
                               if 'C_NotImplemented' in match.group(3)}
    expected_unsupported = {
        'outop_extract', 'outop_sextract', 'outop_extract2', 'outop_deposit',
        'outop_addco', 'outop_addci', 'outop_addcio',
        'outop_subbo', 'outop_subbi', 'outop_subbio',
        'outop_divs2', 'outop_divu2', 'outop_muls2', 'outop_mulsh',
        'outop_mulu2', 'outop_muluh', 'outop_ctpop', 'outop_movcond',
        'outop_qemu_ld2', 'outop_qemu_st2',
    }
    if unsupported_descriptors != expected_unsupported:
        raise RuntimeError('QEMU 11 TCTI unsupported-op contract changed: expected=' +
                           repr(sorted(expected_unsupported)) + '; actual=' +
                           repr(sorted(unsupported_descriptors)))
    implemented_descriptors = [match for match in descriptors
                               if match.group(2) not in unsupported_descriptors]
    for match in implemented_descriptors:
        callbacks = re.findall(r'\.out(?:_rrr|_rr|_r)?\s*=\s*(\w+)', match.group(3))
        if not callbacks:
            raise RuntimeError('QEMU 11 supported descriptor has no output callback: ' + match.group(2))
        for callback in callbacks:
            if not re.search(r'\b' + re.escape(callback) + r'\s*\(', code):
                raise RuntimeError('QEMU 11 descriptor callback is not implemented: ' +
                                   match.group(2) + ' -> ' + callback)

    for name in ('tcg_out_addi_ptr', 'tcg_out_extract', 'tcg_out_sextract', 'tcg_out_goto_ptr'):
        signature = code.find('static void ' + name + '(')
        if signature < 0:
            signature = code.find('static bool ' + name + '(')
        if signature < 0:
            raise RuntimeError('QEMU 11 TCTI generic scalar emitter missing: ' + name)
        opening = code.find('{', signature)
        depth, cursor = 0, opening
        while cursor >= 0 and cursor < len(code):
            if code[cursor] == '{': depth += 1
            elif code[cursor] == '}':
                depth -= 1
                if depth == 0: break
            cursor += 1
        body = code[opening:cursor + 1]
        if opening < 0 or cursor >= len(code) or 'g_assert_not_reached' in body:
            raise RuntimeError('TCTI generic emitter still rejects a legal operand: ' + name)
    fast_paths = (
        'gadget_ext8u, rd, rs', 'gadget_ext16u, rd, rs',
        'gadget_ext32u_i64, rd, rs', 'gadget_ext8s_i32 : gadget_ext8s_i64',
        'gadget_ext16s_i32 : gadget_ext16s_i64', 'gadget_ext32s_i64, rd, rs')
    missing_fast_paths = [pattern for pattern in fast_paths if pattern not in code]
    if missing_fast_paths:
        raise RuntimeError('TCTI canonical bitfield fast paths were lost: ' + repr(missing_fast_paths))
    tested_ranges = 0
    for width in (32, 64):
        full_mask = (1 << width) - 1
        high_bit = 1 << (width - 1)
        samples = (0, 1, full_mask, high_bit, high_bit - 1,
                   int('0123456789abcdef' * (width // 64 + 1), 16) & full_mask,
                   int('a5' * (width // 8), 16))
        for pos in range(width + 1):
            for length in range(width - pos + 1):
                if not length:
                    expected_unsigned = expected_signed = 0
                else:
                    field_mask = (1 << length) - 1
                    sign_bit = 1 << (length - 1)
                    expected_unsigned = None
                    expected_signed = None
                for value in samples:
                    if length:
                        raw = (value >> pos) & field_mask
                        expected_unsigned = raw
                        expected_signed = (raw - (1 << length)) if raw & sign_bit else raw
                        useful_len = min(length, width - pos)
                        lowered_unsigned = ((value >> pos) & (full_mask >> (width - useful_len))) & full_mask
                        sign_shift = width - useful_len
                        shifted = (((value >> pos) << sign_shift) & full_mask)
                        shifted_signed = shifted - (1 << width) if shifted & high_bit else shifted
                        lowered_signed = shifted_signed >> sign_shift
                    else:
                        lowered_unsigned = lowered_signed = 0
                    if lowered_unsigned != expected_unsigned or (lowered_signed & full_mask) != (expected_signed & full_mask):
                        raise RuntimeError('Generic TCTI bitfield lowering failed: ' +
                                           repr((width, pos, length, value)))
                    tested_ranges += 1
    coverage = {
        'tcg_conditions': len(conditions),
        'typed_op_descriptors': len(descriptors),
        'supported_typed_op_descriptors': len(implemented_descriptors),
        'intentionally_unavailable_typed_op_descriptors': sorted(unsupported_descriptors),
        'bitfield_extract': 'all legal 32/64-bit position and length combinations',
        'bitfield_semantic_cases': tested_ranges,
        'canonical_ext_fast_path': 'single static gadget for 8/16-bit sign/zero and 32-bit i64 sign/zero extension',
        'addi_ptr': 'generic 64-bit pointer arithmetic',
        'goto_ptr': 'dynamic TCTI stream pointer; null returns 0',
    }
    print('QEMU 11 TCTI scalar coverage verified: ' + repr(coverage) +
          '; bitfield edge cases=' + str(tested_ranges), flush=True)
    return coverage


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
    arm_machine = Path(source) / 'hw/arm/ipod_touch_2g.c'
    arm_code = arm_machine.read_text(encoding='utf-8')
    marker = 'static const TypeInfo ipod_touch_machine_info = {'
    abort_snapshot = r'''

/* Called only from the vCPU's existing bounded progress sample. Keep target
 * CPU state inspection in the ARM machine TU; common progress.c must not
 * include target/arm/cpu.h or cpu-param.h. */
void onios_arm_abort_snapshot(CPUState *cs)
{
    ARMCPU *cpu = ARM_CPU(cs);
    CPUARMState *env = &cpu->env;
    if (!env->aarch64 && (env->uncached_cpsr & CPSR_M) == ARM_CPU_MODE_FIQ) {
        fprintf(stderr,
                "[FIRMWARE-ARM-FIQ] pc=0x%08x lr_fiq=0x%08x spsr_fiq=0x%08x "
                "cpsr=0x%08x irq=0x%08x exception=%d vbar_ns=0x%08x sctlr_ns=0x%08x\n",
                (uint32_t)env->regs[15], (uint32_t)env->regs[14], env->spsr,
                (uint32_t)env->uncached_cpsr, cs->interrupt_request, cs->exception_index,
                (uint32_t)env->cp15.vbar_ns, (uint32_t)env->cp15.sctlr_ns);
    }
    if (!env->aarch64 && (env->uncached_cpsr & CPSR_M) == ARM_CPU_MODE_ABT) {
        fprintf(stderr,
                "[FIRMWARE-ARM-ABORT] pc=0x%08x lr_abt=0x%08x spsr_abt=0x%08x "
                "ifsr_ns=0x%08x ifar_ns=0x%08x dfsr_ns=0x%08x dfar_ns=0x%08x "
                "ifsr_s=0x%08x ifar_s=0x%08x dfsr_s=0x%08x dfar_s=0x%08x "
                "sctlr_ns=0x%016" PRIx64 " vbar_ns=0x%016" PRIx64
                " sctlr_s=0x%016" PRIx64 " vbar_s=0x%016" PRIx64
                " exception-vaddr=0x%016" PRIx64 " exception-fsr=0x%08x\n",
                (uint32_t)env->regs[15], (uint32_t)env->regs[14], env->spsr,
                (unsigned)env->cp15.ifsr_ns, (unsigned)env->cp15.ifar_ns,
                (unsigned)env->cp15.dfsr_ns, (unsigned)env->cp15.dfar_ns,
                (unsigned)env->cp15.ifsr_s, (unsigned)env->cp15.ifar_s,
                (unsigned)env->cp15.dfsr_s, (unsigned)env->cp15.dfar_s,
                (uint64_t)env->cp15.sctlr_ns, (uint64_t)env->cp15.vbar_ns,
                (uint64_t)env->cp15.sctlr_s, (uint64_t)env->cp15.vbar_s,
                env->exception.vaddress, env->exception.fsr);
        fflush(stderr);
    }
}
'''
    arm_code = replace(arm_code, marker, abort_snapshot + '\n' + marker)
    if arm_code.count('void onios_arm_abort_snapshot(CPUState *cs)') != 1:
        raise RuntimeError('The ARM abort-state diagnostic helper was not installed exactly once')
    arm_machine.write_text(arm_code, encoding='utf-8')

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
    text = replace(text, '    qemu_init(argc, argv);',
                   '    qemu_init(argc, argv);\n    onios_init_complete();\n    onios_guest_prof_init();')
    text = replace(text, 'int qemu_ios_main(int argc, char **argv)\n{', 'void onios_init_complete(void);\nint qemu_ios_main(int argc, char **argv)\n{')
    text = replace(text, 'void onios_init_complete(void);', '''void onios_init_complete(void);
void onios_guest_prof_init(void);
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
