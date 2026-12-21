"""Extract the production guest-address widening function for an offline oracle.

The C probe supplies minimal TCG temporary allocation primitives. It executes
the actual patched address function, not an ARM guest or firmware image.
"""
from pathlib import Path
from tci_contract import definition


def prepare(source, destination):
    source, destination = Path(source), Path(destination)
    path = source / 'tcg/tcg-op-ldst.c'
    text = path.read_text(encoding='utf-8')
    function = definition(text, 'static TCGTemp *tci_extend_addr(TCGTemp *addr)')
    guard = '#if defined(CONFIG_TCG_INTERPRETER) || defined(CONFIG_TCG_THREADED_INTERPRETER)'
    if function.count(guard) != 1:
        raise RuntimeError('TCTI guest-address widening must share the TCI guard')
    destination.mkdir(parents=True, exist_ok=True)
    include = destination / 'tcti-address-generated.inc'
    include.write_text('/* Exact production address function. */\n' + function, encoding='utf-8')
    return include, {
        'address_types': ['I32', 'I64'],
        'i32_address': 'zero-extended before 64-bit fast/slow memory paths',
        'i64_address': 'unchanged',
        'upper_half_poisoning': True,
        'address_native_cases': 8192,
        'source': 'tcg/tcg-op-ldst.c::tci_extend_addr',
        'guest_code_executed': False,
    }
