"""Extract real generated gadgets for an independent native AArch64 oracle.

This does not execute an Apple firmware image or alter guest code. It exercises
the same generated gadget bodies that are linked into the iOS interpreter.
"""
from pathlib import Path
import re
from tci_contract import definition


OPERATIONS = ('add', 'sub', 'mul', 'and', 'andc', 'or', 'orc', 'xor', 'eqv',
              'shl', 'shr', 'sar', 'rotl', 'rotr', 'clz', 'ctz', 'divu', 'remu')
REGISTERS = ((2, 0, 1), (0, 0, 1), (1, 0, 1), (12, 10, 11))


def prepare(source, work):
    backend = Path(source) / 'tcg/aarch64-tcti'
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    wanted = {'gadget_exit_tb', 'gadget_br_indirect', 'gadget_goto_ptr_arg0'}
    cases = []
    for width in (32, 64):
        for operation_index, operation in enumerate(OPERATIONS):
            for dest, left, right in REGISTERS:
                name = f'gadget_{operation}_i{width}_arg{dest}_arg{left}_arg{right}'
                load_left = f'gadget_movi_i{width}_arg{left}'
                load_right = f'gadget_movi_i{width}_arg{right}'
                store = f'gadget_st_i{width}_arg{dest}_arg14'
                wanted.update((name, load_left, load_right, store))
                cases.append((name, operation_index, width, load_left, load_right, store))
    wanted.update(('gadget_movi_i64_arg0', 'gadget_movi_i64_arg1',
                   'gadget_st_i64_arg0_arg14', 'gadget_st_i64_arg1_arg14'))
    # Lower the real extract emitters into a stream, then execute that stream.
    # A Python copy of the expected mask formula cannot catch emitter errors.
    tables = {}
    extract_cases = []

    def table_entry(table, registers):
        name = table + '_arg' + '_arg'.join(map(str, registers))
        wanted.add(name)
        tables.setdefault(table, {})[registers] = name

    for width in (32, 64):
        table_entry(f'gadget_movi_i{width}', (13,))
        for dest, source, unused in REGISTERS:
            wanted.update((f'gadget_movi_i{width}_arg{source}',
                           f'gadget_st_i{width}_arg{dest}_arg14'))
            extract_cases.append((width, dest, source))
            table_entry(f'gadget_movi_i{width}', (dest,))
            for table in (f'gadget_mov_i{width}', 'gadget_ext8u', 'gadget_ext16u',
                          f'gadget_ext8s_i{width}', f'gadget_ext16s_i{width}'):
                table_entry(table, (dest, source))
            if width == 64:
                for table in ('gadget_ext32u_i64', 'gadget_ext32s_i64'):
                    table_entry(table, (dest, source))
            table_entry(f'gadget_shr_i{width}', (dest, source, 13))
            for operation in ('shl', 'sar', 'and'):
                table_entry(f'gadget_{operation}_i{width}', (dest, dest, 13))
    # Generated simple gadgets have only an inline asm body. Extract that exact
    # definition, without regenerating operations in the test or copying tables.
    pattern = re.compile(
        r'(?m)^(?:static )?__attribute__\(\(naked\)\) void '
        r'(gadget_\w+)\(void\)\s*\n\{.*?^\}', re.S)
    definitions = {}
    collections = ('misc', 'mov', 'store', 'arithmetic', 'logical', 'bitwise', 'extension')
    for collection in collections:
        path = backend / f'tcti_{collection}_gadgets.c'
        for match in pattern.finditer(path.read_text(encoding='utf-8')):
            name = match.group(1)
            if name in wanted:
                if name in definitions:
                    raise RuntimeError('Duplicate generated gadget: ' + name)
                definitions[name] = match.group(0)
    missing = sorted(wanted - definitions.keys())
    if missing:
        raise RuntimeError('Native scalar oracle lacks actual generated gadgets: ' + repr(missing))
    output = work / 'tcti-scalar-generated.inc'
    lines = ['/* Exact generated production gadgets: do not edit. */']
    lines.extend(definitions[name] for name in sorted(definitions))
    for name, entries in sorted(tables.items()):
        dimensions = '[TCG_TARGET_NB_REGS]' * len(next(iter(entries)))
        lines.append(f'static const void *{name}{dimensions} = {{')
        for registers, function in sorted(entries.items()):
            indexes = ''.join(f'[{register}]' for register in registers)
            lines.append(f'    {indexes} = (const void *){function},')
        lines.append('};')
    target = (backend / 'tcg-target.c.inc').read_text(encoding='utf-8')
    for signature in (
            'static void tcg_out_tcti_movi(TCGContext *s, TCGType type, TCGReg reg,',
            'static void tcg_out_tcti_shift(TCGContext *s, TCGType type, TCGOpcode op,',
            'static void tcg_out_extract(TCGContext *s, TCGType type, TCGReg rd,',
            'static void tcg_out_sextract(TCGContext *s, TCGType type, TCGReg rd,'):
        lines.append(definition(target, signature))
    lines.append('static const ExtractCase extract_cases[] = {')
    for width, dest, source in extract_cases:
        lines.append(f'    {{{width}, {dest}, {source}, gadget_movi_i{width}_arg{source}, '
                     f'gadget_st_i{width}_arg{dest}_arg14}},')
    lines.append('};')
    lines += ['static const ScalarCase scalar_cases[] = {']
    for name, operation, width, load_left, load_right, store in cases:
        lines.append(f'    {{"{name}", {operation}, {width}, {name}, {load_left}, {load_right}, {store}}},')
    lines += ['};', '']
    output.write_text('\n'.join(lines), encoding='utf-8')
    return output, {'generated_gadgets': len(definitions), 'scalar_variants': len(cases),
                    'scalar_native_cases': len(cases) * 425, 'chain_native_cases': 4,
                    'operand_widths': [32, 64], 'register_overlap_variants': len(REGISTERS),
                    'mutable_tb_chain': True, 'dynamic_goto_pointer': True,
                    'extract_emitters': ['tcg_out_extract', 'tcg_out_sextract'],
                    'extract_oracle': 'execute exact production emitter output',
                    'extract_position_length_pairs_per_alias': 2706,
                    'extract_native_cases': 281424,
        'guest_boot_tested': False}
