"""Verify the patched TCTI helper-call ABI and extract its real call gadget.

The accompanying native probe executes only the generated AArch64 host gadget
on an Xcode macOS AArch64 runner. It does not execute guest code or firmware.
"""
from pathlib import Path
import re

MAX_HELPER_ARGS = 7
CALL_REGISTERS = tuple(range(8))


def _helper_arg_limit(source):
    path = Path(source) / 'include/tcg/helper-info.h'
    text = path.read_text(encoding='utf-8')
    matches = re.findall(r'^#define\s+MAX_CALL_IARGS\s+(\d+)\s*$', text, re.M)
    if len(matches) != 1 or int(matches[0]) != MAX_HELPER_ARGS:
        raise RuntimeError('Pinned QEMU helper-info.h MAX_CALL_IARGS contract changed')
    return int(matches[0])


def _patch_call_registers(target, max_call_iargs):
    if max_call_iargs < 0 or max_call_iargs > len(CALL_REGISTERS):
        raise RuntimeError('TCTI call gadget cannot satisfy QEMU MAX_CALL_IARGS')
    pattern = re.compile(
        r'(?ms)^static const int tcg_target_call_iarg_regs\[\]\s*=\s*\{([^}]*)\};'
        r'(?:\s*QEMU_BUILD_BUG_ON\(ARRAY_SIZE\(tcg_target_call_iarg_regs\)\s*<\s*MAX_CALL_IARGS\);)?')
    matches = list(pattern.finditer(target))
    if len(matches) != 1:
        raise RuntimeError('TCTI helper argument register array is missing or duplicated')
    match = matches[0]
    body = match.group(1)
    body = re.sub(r'/\*.*?\*/|//[^\n]*', '', body, flags=re.S)
    tokens = [token.strip() for token in body.split(',') if token.strip()]
    if any(not re.fullmatch(r'TCG_REG_R\d+', token) for token in tokens):
        raise RuntimeError('TCTI helper argument register array has an unexpected token')
    regs = [int(re.fullmatch(r'TCG_REG_R(\d+)', token).group(1)) for token in tokens]
    if regs not in (list(range(6)), list(CALL_REGISTERS)):
        raise RuntimeError('TCTI helper argument register array has an unexpected shape')
    lines = ['static const int tcg_target_call_iarg_regs[] = {']
    lines.extend('    TCG_REG_R%d,' % reg for reg in CALL_REGISTERS)
    lines.append('};')
    lines.append('QEMU_BUILD_BUG_ON(ARRAY_SIZE(tcg_target_call_iarg_regs) < MAX_CALL_IARGS);')
    patched = target[:match.start()] + '\n'.join(lines) + target[match.end():]
    gate = 'QEMU_BUILD_BUG_ON(ARRAY_SIZE(tcg_target_call_iarg_regs) < MAX_CALL_IARGS);'
    if patched.count(gate) != 1:
        raise RuntimeError('TCTI helper argument register build gate is missing or duplicated')
    return patched


def _verify_i128_contract(target):
    required = (
        '#define TCG_TARGET_CALL_ARG_I128        TCG_CALL_ARG_NORMAL',
        '#define TCG_TARGET_CALL_RET_I128        TCG_CALL_RET_NORMAL',
    )
    missing = [line for line in required if line not in target]
    if missing:
        raise RuntimeError('TCTI must pass and return i128 in AAPCS64 registers: ' + repr(missing))


def _extract_call_gadget(generated_source):
    text = Path(generated_source).read_text(encoding='utf-8')
    pattern = re.compile(
        r'(?ms)^__attribute__\(\(naked\)\) void gadget_call\(void\)\s*\{.*?^\}')
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        raise RuntimeError('Generated TCTI source must contain exactly one naked gadget_call')
    function = matches[0].group(0)
    assembly = [re.sub(r'\s+', ' ', line.strip()) for line in
                re.findall(r'^\s*"(.*?)\\n"\s*$', function, re.M)]
    if not assembly:
        raise RuntimeError('Generated gadget_call contains no extractable assembly lines')
    expected = (
        'ldr x27, [x28], #8',
        'str x28, [x25]',
        'stp x14, x15, [sp, #-16]!',
        'stp x28, lr, [sp, #-16]!',
        'blr x27',
        'mov x27, x0',
        'ldp x28, lr, [sp], #16',
        'ldp x14, x15, [sp], #16',
        'mov x0, x27',
        'ldr x27, [x28], #8',
        'br x27',
    )
    # Checking the whole extracted body protects x0-x7 at helper entry and x1
    # at return, including both destinations of pair-load instructions.
    if tuple(assembly) != expected:
        raise RuntimeError('Generated gadget_call argument/state/i128 ABI sequence changed')
    return function + '\n'


def _call_registers(target):
    pattern = re.compile(
        r'(?ms)^static const int tcg_target_call_iarg_regs\[\]\s*=\s*\{([^}]*)\};')
    matches = list(pattern.finditer(target))
    if len(matches) != 1:
        raise RuntimeError('TCTI helper argument register array is missing or duplicated')
    body = re.sub(r'/\*.*?\*/|//[^\n]*', '', matches[0].group(1), flags=re.S)
    tokens = [token.strip() for token in body.split(',') if token.strip()]
    if any(not re.fullmatch(r'TCG_REG_R\d+', token) for token in tokens):
        raise RuntimeError('TCTI helper argument register array has an unexpected token')
    return [int(re.fullmatch(r'TCG_REG_R(\d+)', token).group(1)) for token in tokens]


def _call_register_setup(registers):
    if registers != list(CALL_REGISTERS):
        raise RuntimeError('TCTI helper arguments must map in order to AAPCS64 x0-x7')
    lines = ['#define TCTI_CALL_ARG_COUNT %d' % len(registers),
             '#define TCTI_CALL_ARG_SETUP \\']
    for index, reg in enumerate(registers):
        suffix = ' \\' if index + 1 < len(registers) else ''
        lines.append('    "ldr x%d, [x19, #%d]\\n"%s' % (reg, index * 8, suffix))
    return '\n'.join(lines) + '\n'


def prepare(source, destination):
    """Widen helper args, gate QEMU's supported helper count, extract gadget."""
    source, destination = Path(source), Path(destination)
    max_call_iargs = _helper_arg_limit(source)
    target_path = source / 'tcg/aarch64-tcti/tcg-target.c.inc'
    target_text = target_path.read_text(encoding='utf-8')
    _verify_i128_contract(target_text)
    target_text = _patch_call_registers(target_text, max_call_iargs)
    target_path.write_text(target_text, encoding='utf-8')
    target_text = target_path.read_text(encoding='utf-8')
    call_registers = _call_registers(target_text)
    if len(call_registers) < max_call_iargs:
        raise RuntimeError('TCTI helper argument array is shorter than MAX_CALL_IARGS')
    gadget_path = source / 'tcg/aarch64-tcti/tcti_misc_gadgets.c'
    gadget = _extract_call_gadget(gadget_path)
    destination.mkdir(parents=True, exist_ok=True)
    include = destination / 'tcti-call-gadget.inc'
    include.write_text(gadget + _call_register_setup(call_registers), encoding='utf-8')
    return {
        'registers': [f'x{reg}' for reg in call_registers],
        'qemu_max_helper_args': max_call_iargs,
        'qemu_build_bug_gate': True,
        'i128_argument_abi': 'TCG_CALL_ARG_NORMAL',
        'i128_return_abi': 'TCG_CALL_RET_NORMAL',
        'generated_call_gadget': str(gadget_path),
        'native_test_include': str(include),
        'i128_high_return_register': 'x1-preserved-by-gadget',
        'guest_code_executed': False,
    }
