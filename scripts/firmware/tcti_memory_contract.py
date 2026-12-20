"""Extract memory gadgets for native soft-MMU mechanics, with a synthetic TLB.

Production tcti-layout.h independently derives offsets from exact QEMU types.
No firmware, encryption, signing or guest program is involved.
"""
from pathlib import Path
import re

LOADS = (('ub', 1, False), ('sb', 1, True), ('leuw', 2, False),
         ('lesw', 2, True), ('leul', 4, False), ('lesl', 4, True),
         ('leq', 8, False))
STORES = (('ub', 1, False), ('leuw', 2, False), ('leul', 4, False),
          ('leq', 8, False))
ALIASES = ((0, 1), (1, 1), (12, 0), (0, 0))


def prepare(source, work):
    backend = Path(source) / 'tcg/aarch64-tcti'
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    wanted = {'gadget_exit_tb'}
    cases = []
    for store, operations in ((False, LOADS), (True, STORES)):
        for operation, size, signed in operations:
            for width in (32, 64):
                # A TCG i32 value cannot represent an eight-byte access.
                if width == 32 and size == 8:
                    continue
                for dest, address in ALIASES:
                    wanted.update((f'gadget_movi_i64_arg{address}',
                                   f'gadget_movi_i64_arg{dest}',
                                   f'gadget_st_i64_arg{dest}_arg14'))
                    for subtype in ('aligned', 'unaligned', 'slowpath'):
                        for mmu in (range(6) if subtype != 'slowpath' else (0,)):
                            suffix = f'idx{mmu}' if subtype != 'slowpath' else 'off0'
                            name = (f'gadget_qemu_{"st" if store else "ld"}_{operation}_'
                                    f'{subtype}_{suffix}_i{width}_arg{dest}_arg{address}')
                            wanted.add(name)
                            cases.append((name, store, size, signed, width, dest, address,
                                          subtype == 'aligned', subtype == 'slowpath', mmu))
    pattern = re.compile(
        r'(?m)^(?:static )?__attribute__\(\(naked\)\) void '
        r'(gadget_\w+)\(void\)\s*\n\{.*?^\}', re.S)
    definitions = {}
    for path in sorted(backend.glob('tcti_*_gadgets.c')):
        for match in pattern.finditer(path.read_text(encoding='utf-8')):
            if match.group(1) in wanted:
                if match.group(1) in definitions:
                    raise RuntimeError('Duplicate generated memory gadget: ' + match.group(1))
                definitions[match.group(1)] = match.group(0)
    missing = sorted(wanted - definitions.keys())
    if missing:
        raise RuntimeError('Native memory oracle lacks generated gadgets: ' + repr(missing))
    i32_signed = definitions[
        'gadget_qemu_ld_lesl_aligned_idx0_i32_arg0_arg1']
    i64_signed = definitions[
        'gadget_qemu_ld_lesl_aligned_idx0_i64_arg0_arg1']
    i32_asm = re.findall(r'^\s*"([^"]+)\\n"', i32_signed, re.M)
    i64_asm = re.findall(r'^\s*"([^"]+)\\n"', i64_signed, re.M)
    if 'ldr w0, [x1, x27] ' not in i32_asm or \
            'ldrsw x0, [x1, x27] ' not in i64_asm:
        raise RuntimeError('Signed 32-bit load must zero-extend for i32 and sign-extend for i64')
    lines = ['/* Exact generated production gadgets: do not edit. */']
    lines.extend(definitions[name] for name in sorted(definitions))
    lines.append('static const MemoryCase memory_cases[] = {')
    for name, store, size, signed, width, dest, address, aligned, slow, mmu in cases:
        lines.append(f'    {{"{name}", {int(store)}, {size}, {int(signed)}, {width}, '
                     f'{int(dest == address)}, {int(aligned)}, {int(slow)}, {mmu}, {name}, '
                     f'gadget_movi_i64_arg{dest}, gadget_movi_i64_arg{address}, '
                     f'gadget_st_i64_arg{dest}_arg14}},')
    lines += ['};', '']
    path = work / 'tcti-memory-generated.inc'
    path.write_text('\n'.join(lines), encoding='utf-8')
    return path, {'generated_gadgets': len(definitions), 'memory_variants': len(cases),
                  'synthetic_tlb_mmu_indices': 6, 'operand_widths': [32, 64],
                  'register_overlap_variants': len(ALIASES),
                  'access_sizes': [1, 2, 4, 8], 'slow_helper_signed_return': 'x0',
                  'native_address_cases_per_variant': 9,
                  'native_tlb_validity_cases_per_address': 2,
                  'signed_32bit_load_i32': 'ldr W; zero-extended host result',
                  'signed_32bit_load_i64': 'ldrsw X; sign-extended host result',
                  'memory_native_cases': len(cases) * 18,
                  'tlb_layout': 'synthetic compiler offsets; production uses QEMU compiler offsets',
                  'guest_code_executed': False}
