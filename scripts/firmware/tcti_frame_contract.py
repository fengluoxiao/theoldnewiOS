"""Extract the actual QEMU allocator and patched TCTI stack declarations.

This is an offline host-memory contract, not guest boot or device evidence.
"""
from pathlib import Path
import re
from tci_contract import definition


def prepare(source, destination):
    source, destination = Path(source), Path(destination)
    allocator = (source / 'tcg/tcg.c').read_text(encoding='utf-8')
    target = (source / 'tcg/aarch64-tcti/tcg-target.c.inc').read_text(encoding='utf-8')
    header = (source / 'include/tcg/tcg.h').read_text(encoding='utf-8')
    constants = []
    for name in ('CPU_TEMP_BUF_NLONGS', 'TCG_STATIC_FRAME_SIZE', 'TCG_STATIC_CALL_ARGS_SIZE'):
        matches = re.findall(r'^#define ' + name + r'\s+[^\n]+', header, re.M)
        if len(matches) != 1:
            raise RuntimeError('Pinned TCTI frame constant moved: ' + name)
        constants += matches
    declarations = re.findall(
        r'^    (?:_Alignas\(16\) )?long tcg_temps\[[^\]]+\];', target, re.M)
    bases = re.findall(r'^    uintptr_t sp_value = [^\n]+;', target, re.M)
    frames = re.findall(r'    tcg_set_frame\(s, TCG_REG_CALL_STACK,[^;]+;', target)
    if len(declarations) != 1 or len(bases) != 1 or len(frames) != 1:
        raise RuntimeError('Pinned TCTI execution/allocator frame points moved')
    text = '\n'.join(constants) + '\n'
    text += definition(allocator, 'void tcg_set_frame(TCGContext *s, TCGReg reg, intptr_t start, intptr_t size)')
    text += definition(allocator, 'static void temp_allocate_frame(TCGContext *s, TCGTemp *ts)')
    text += 'static void initialize_frame(TCGContext *s)\n{\n' + frames[0] + '\n}\n'
    # Copy the executable declaration and base expression: retaining an old
    # end-pointer or omitting the call area must fail this test.
    text += 'static int check_execution_frame(void)\n{\n'
    text += declarations[0] + '\n' + bases[0] + '\n'
    text += '    return exercise_frame((void *)sp_value, tcg_temps, sizeof(tcg_temps));\n}\n'
    destination.mkdir(parents=True, exist_ok=True)
    path = destination / 'tcti-frame-contract.inc'
    path.write_text(text, encoding='utf-8')
    return path


if __name__ == '__main__':
    import sys
    print(prepare(*sys.argv[1:]))
