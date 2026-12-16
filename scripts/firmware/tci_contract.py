"""Extract the pinned allocator and TCI encoders for an offline range check.

The C harness supplies a small host allocation scaffold, not guest execution
or the full QEMU ABI. Actual allocation/encoding function bodies are retained.
"""
from pathlib import Path
import re


def definition(text, signature):
    if text.count(signature) != 1:
        raise RuntimeError('Pinned TCI contract no longer matches: ' + signature)
    start = text.index(signature)
    return text[start:text.index('\n}\n', start) + 3]


def prepare(source, destination, suffix):
    source, destination = Path(source), Path(destination)
    allocator = (source / 'tcg/tcg.c').read_text(encoding='utf-8')
    encoder = (source / 'tcg/tci/tcg-target.c.inc').read_text(encoding='utf-8')
    constants = re.findall(r'^#define TB_META_(?:CHUNK|GUARD)\s+[^\n]+', allocator, re.M)
    if len(constants) != 2:
        raise RuntimeError('Pinned TB layout constants changed')
    text = '\n'.join(constants) + '\n'
    text += definition(allocator, 'TranslationBlock *tcg_tb_alloc(TCGContext *s)')
    text += definition(encoder, 'static bool patch_reloc(')
    text += definition(encoder, 'static void tcg_out_op_p(')
    path = destination / ('tci-contract-' + suffix + '.inc')
    path.write_text(text, encoding='utf-8')
    return path
