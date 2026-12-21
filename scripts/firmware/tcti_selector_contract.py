"""Extract production memory selector/emission with distinct leaf sentinels.

Only host C runs. A pre-fix extraction exercises the same oracle and must fail.
"""
from pathlib import Path
import hashlib
import re
from tci_contract import definition

LOADS = (("ub", 0), ("sb", 8), ("leuw", 1), ("lesw", 9),
         ("leul", 2), ("lesl", 10), ("leq", 3),
         ("beuw", 17), ("besw", 25), ("beul", 18),
         ("besl", 26), ("beq", 19))
STORES = (("ub", 0), ("leuw", 1), ("leul", 2), ("leq", 3),
          ("beuw", 17), ("beul", 18), ("beq", 19))


def _validate_generated_tables(backend, selector_tables):
    """Check that production table dimensions retain the expected leaf names."""
    leaf_tables, mmu_tables = {}, {}
    for path in sorted(backend.glob('tcti_qemu_*_gadgets.c')):
        text = path.read_text(encoding='utf-8')
        for name, body in re.findall(
                r'const void\s*\*\s*(gadget_qemu_\w+)\[16\]\[16\] = \{(.*?)\n\};',
                text, re.S):
            if name in leaf_tables:
                raise RuntimeError('Duplicate generated memory table: ' + name)
            leaf_tables[name] = re.findall(r'\b(gadget_\w+_arg\d+_arg\d+)\b', body)
        for name, body in re.findall(
                r'const void \*\(\*(gadget_qemu_\w+)\[6\]\)\[16\]\[16\] = \{(.*?)\n\};',
                text, re.S):
            if name in mmu_tables:
                raise RuntimeError('Duplicate generated MMU table: ' + name)
            mmu_tables[name] = re.findall(r'&\s*(gadget_\w+)', body)
    if len(leaf_tables) != 458 or len(mmu_tables) != 68:
        raise RuntimeError('Unexpected generated memory table inventory: ' +
                           f'leaf={len(leaf_tables)} mmu={len(mmu_tables)}')
    mmu_expected = {}
    for leaf_name in leaf_tables:
        match = re.fullmatch(r'(gadget_qemu_\w+)_idx([0-5])_i(32|64)', leaf_name)
        if match:
            base, index, width = match.groups()
            key = f'{base}_i{width}_by_mmu'
            mmu_expected.setdefault(key, [None] * 6)[int(index)] = leaf_name
    if any(any(item is None for item in values) for values in mmu_expected.values()):
        raise RuntimeError('Generated memory MMU table has a missing index')
    if len(mmu_expected) != 68:
        raise RuntimeError('Unexpected generated MMU index group count')
    for name, expected in mmu_expected.items():
        if mmu_tables.get(name) != expected:
            raise RuntimeError('Generated memory MMU mapping changed: ' + name)
    for name in leaf_tables:
        expected = [f'{name}_arg{data}_arg{addr}' for data in range(16) for addr in range(16)]
        if leaf_tables.get(name) != expected:
            raise RuntimeError('Generated memory register mapping changed: ' + name)
    for name in selector_tables:
        if name not in leaf_tables:
            raise RuntimeError('Selector names a missing generated memory table: ' + name)
    return len(leaf_tables) * 256, len(mmu_tables) * 6


def _case_count():
    count = 0
    for store in range(2):
        for width in range(2):
            for size in range(4):
                if not width and size == 3:
                    continue
                signs = 1 if store else 2
                endians = 2 if size else 1
                splits = 2 if size == 3 else 1
                count += 3 * signs * endians * 8 * 2 * 6 * splits * 32 * 256
    return count


def prepare(source, work):
    source, work = Path(source), Path(work)
    target = (source / 'tcg/aarch64-tcti/tcg-target.c.inc').read_text(encoding='utf-8')
    memop = (source / 'include/exec/memop.h').read_text(encoding='utf-8')
    memidx = (source / 'include/exec/memopidx.h').read_text(encoding='utf-8')
    selector = definition(target, 'static const void *tcti_select_qemu_gadget(')
    emitter = definition(target, 'static void tcg_out_tcti_qemu_ldst(')
    fixed = 'tcg_out_nullary_gadget(s, gadget);'
    before = 'tcg_out_binary_gadget(s, gadget, data, addr);'
    if emitter.count(fixed) != 1 or before in emitter:
        raise RuntimeError('Production memory emitter must publish its selected leaf once')
    enum_start = memop.index('typedef enum MemOp {')
    enum_end = memop.index('} MemOp;', enum_start) + len('} MemOp;')
    lines = ['/* Exact production selector and emission bodies; no guest. */',
             f'#define TCTI_SELECTOR_EXPECTED_CASES UINT64_C({_case_count()})',
             memop[enum_start:enum_end], 'typedef uint32_t MemOpIdx;']
    for signature in ('static inline unsigned memop_tlb_alignment_bits(',
                      'static inline unsigned memop_alignment_bits('):
        lines.append(definition(memop, signature))
    for signature in ('static inline MemOpIdx make_memop_idx(',
                      'static inline MemOp get_memop(',
                      'static inline unsigned get_mmuidx('):
        lines.append(definition(memidx, signature))
    lines += ['#define MO_LEQ MO_LEUQ', '#define MO_BEQ MO_BEUQ',
              '#define TCTI_TLB_FAST_MMU_INDICES 6', '#define TCTI_TLB_PAGE_BITS 12',
              'static unsigned target_page_bits = 12;',
              '#define TARGET_PAGE_BITS target_page_bits',
              'static const void *sentinel_words[100000];',
              'static const void *(*expected_tables[2][2][32][3][6])[16];']
    initializers = []
    table_names = []
    for store, operations in ((False, LOADS), (True, STORES)):
        kind = 'st' if store else 'ld'
        for operation, opcode in operations:
            for width_index, width in enumerate((32, 64)):
                for subtype_index, subtype in enumerate(('aligned', 'unaligned', 'slowpath')):
                    if subtype != 'slowpath' and opcode & 16:
                        continue
                    for mmu in (range(6) if subtype != 'slowpath' else (0,)):
                        suffix = f'idx{mmu}' if subtype != 'slowpath' else 'off0'
                        name = f'gadget_qemu_{kind}_{operation}_{subtype}_{suffix}_i{width}'
                        lines.append(f'static const void *{name}[16][16];')
                        initializers.append(f'    FILL_TABLE({name}); expected_tables[{int(store)}][{width_index}]'
                                            f'[{opcode}][{subtype_index}][{mmu}] = {name};')
                        table_names.append(name)
                    if subtype != 'slowpath':
                        table = f'gadget_qemu_{kind}_{operation}_{subtype}_i{width}_by_mmu'
                        lines.append(f'static const void *(*{table}[6])[16][16] = {{')
                        lines.extend(f'    &gadget_qemu_{kind}_{operation}_{subtype}_idx{mmu}_i{width},'
                                     for mmu in range(6))
                        lines.append('};')
    leaf_entries, mmu_entries = _validate_generated_tables(
        source / 'tcg/aarch64-tcti', table_names)
    lines.append(selector)
    lines.append(definition(target, 'static void tcg_out_nullary_gadget('))
    lines.append(definition(target, 'static void tcg_out_binary_gadget('))
    lines.append(definition(target, 'static bool tcti_fast_alignment(MemOp opc, bool *is_aligned)\n'))
    # The explicit cast only preserves the pre-fix second lookup without
    # discarding const qualifiers. Sentinels are readable data, never executed.
    negative = ('tcg_out_binary_gadget(s, '
                '(const void *(*)[TCG_TARGET_NB_REGS])gadget, data, addr);')
    lines.append(emitter.replace(fixed, '#ifdef TCTI_SELECTOR_NEGATIVE_CONTROL\n    ' +
                                 negative + '\n#else\n    ' + fixed + '\n#endif'))
    lines += ['static void initialize_selector_tables(void)', '{',
              '    size_t next = 0;',
              '    for (size_t i = 0; i < sizeof(sentinel_words)/sizeof(sentinel_words[0]); i++)',
              '        sentinel_words[i] = (const void *)(uintptr_t)UINT64_C(0xBAD0BAD0);',
              '#define FILL_TABLE(name) do { for (unsigned d=0; d<16; d++) for (unsigned a=0; a<16; a++) name[d][a] = &sentinel_words[next++]; } while (0)',
              *initializers, '#undef FILL_TABLE',
              '    /* Old double indexing reads at most 255 words past a selected leaf. */',
              '    if (next + 255 >= sizeof(sentinel_words)/sizeof(sentinel_words[0])) abort();',
              '}']
    work.mkdir(parents=True, exist_ok=True)
    fixed_path = work / 'tcti-selector-generated.inc'
    text = '\n'.join(lines) + '\n'
    fixed_path.write_text(text, encoding='utf-8')
    return fixed_path, {
        'register_pairs': 256, 'declared_memory_tables': 458,
        'selector_table_variants': len(table_names),
        'covered_selector_tables': len([name for name in table_names
                                        if not (name.endswith('_i32') and
                                                ('_leq_' in name or '_beq_' in name))]),
        'generated_leaf_entries_verified': leaf_entries,
        'generated_mmu_entries_verified': mmu_entries,
        'selector_native_cases': _case_count(),
        'mmu_indices': 32, 'target_page_bits': [10, 12, 14],
        'operand_widths': [32, 64], 'endianness': ['little', 'big'],
        'atomicity_variants': 6, 'split_ul_combinations': 'independent flag for 64-bit operations',
        'selected_leaf_emitted_once': True,
        'stream_words': 2, 'memopidx_preserved': True,
        'source': 'production selector + alignment + memory emission',
        'pre_fix_negative_control': 'TCTI_SELECTOR_NEGATIVE_CONTROL=1; old double-index emitter must exit 2',
        'source_hashes': {
            'selector_body_sha256': hashlib.sha256(selector.encode()).hexdigest(),
            'emitter_body_sha256': hashlib.sha256(emitter.encode()).hexdigest(),
            'include/exec/memop.h': hashlib.sha256(memop.encode()).hexdigest(),
            'include/exec/memopidx.h': hashlib.sha256(memidx.encode()).hexdigest(),
        },
        'guest_code_executed': False,
    }
