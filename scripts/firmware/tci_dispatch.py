"""Generate static threaded dispatch around the unchanged pinned TCI cases.

Only the interpreter is compiled. Guest TCI bytecode remains data, never
native machine code; no executable buffer or per-guest specialization.
"""
from pathlib import Path
import re


SIGNATURE = 'uintptr_t QEMU_DISABLE_CFI tcg_qemu_tb_exec('


def variants(source):
    start = source.index(SIGNATURE)
    end = source.index('\n}\n', start) + 3
    original = source[start:end]
    names = re.findall(r'^        case (INDEX_op_\w+):', original, re.M)
    if len(names) != 79 or len(set(names)) != len(names):
        raise RuntimeError('Pinned TCI opcode set changed')
    switch = original.replace(SIGNATURE, 'static uintptr_t QEMU_DISABLE_CFI onios_tci_switch_exec(', 1)
    threaded = original.replace(SIGNATURE, 'static uintptr_t QEMU_DISABLE_CFI onios_tci_thread_exec(', 1)
    table = '        static const void *const onios_targets[256] = {\n'
    table += '            [0 ... 255] = &&onios_invalid,\n'
    table += ''.join(f'            [{n}] = &&onios_{n},\n' for n in names)
    table += '        };\n'
    decode = '''        insn = *tb_ptr++;
        opc = extract32(insn, 0, 8);
'''
    if threaded.count(decode) != 1:
        raise RuntimeError('Pinned TCI decode changed')
    threaded = threaded.replace(decode, table + '        ONIOS_TCI_NEXT();\n')
    for name in names:
        threaded = threaded.replace(f'        case {name}:', f'        case {name}:\nonios_{name}:')
    if len(re.findall(r'^            break;', threaded, re.M)) != 77:
        raise RuntimeError('Pinned TCI case exits changed')
    threaded = re.sub(r'^            break;', '            ONIOS_TCI_NEXT();', threaded, flags=re.M)
    if threaded.count('            continue;') != 1:
        raise RuntimeError('Pinned TCI branch exit changed')
    threaded = threaded.replace('            continue;', '            ONIOS_TCI_BRANCH_NEXT();')
    threaded = threaded.replace('        default:\n            g_assert_not_reached();',
                                '        default:\nonios_invalid:\n            g_assert_not_reached();')
    # Assert every operation, helper call, barrier and return is unchanged.
    actual = threaded[threaded.index('        switch (opc)'):]
    actual = re.sub(r'^onios_\w+:\n', '', actual, flags=re.M)
    actual = actual.replace('ONIOS_TCI_NEXT();', 'break;').replace('ONIOS_TCI_BRANCH_NEXT();', 'continue;')
    expected = original[original.index('        switch (opc)'):]
    if actual != expected:
        raise RuntimeError('TCI operation bodies changed during dispatch generation')
    macros = '''#define ONIOS_TCI_NEXT() do { \\
    insn = *tb_ptr++; opc = extract32(insn, 0, 8); \\
    goto *onios_targets[opc]; \\
} while (0)
#define ONIOS_TCI_BRANCH_NEXT() ONIOS_TCI_NEXT()
'''
    return start, end, switch, macros + threaded + '\n#undef ONIOS_TCI_NEXT\n#undef ONIOS_TCI_BRANCH_NEXT\n', names


def patch(source, root):
    path = Path(source) / 'tcg/tci.c'
    text = path.read_text(encoding='utf-8')
    start, end, switch, threaded, names = variants(text)
    text = text[:start] + switch + '\n' + threaded + '\n#include "onios-tci-dispatch.inc"\n' + text[end:]
    path.write_text(text, encoding='utf-8')
    (path.parent / 'onios-tci-dispatch.inc').write_text(
        (Path(root) / 'firmware/engine/tci-dispatch.inc').read_text(encoding='utf-8'), encoding='utf-8')
    return names


def prepare_contract(source, destination):
    source, destination = Path(source), Path(destination)
    text = (source/'tcg/tci.c').read_text(encoding='utf-8')
    start, end, switch, threaded, names = variants(text)
    cond = (source/'include/tcg/tcg-cond.h').read_text(encoding='utf-8')
    cond = cond[cond.index('typedef enum {'):cond.index('} TCGCond;') + len('} TCGCond;')]
    enum = 'typedef enum {\n' + ',\n'.join(names) + '\n} TCGOpcode;\n'
    helpers = text[text.index('static void tci_args_l('):start]
    out = destination/'tci-dispatch-contract.inc'
    out.write_text(enum + cond + '\n' + helpers + switch + '\n' + threaded, encoding='utf-8')
    return out
