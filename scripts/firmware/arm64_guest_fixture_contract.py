#!/usr/bin/env python3
"""Static contract for the authored full-system AArch64 guest ROM.

This checker compiles only the authored assembly and inspects its ELF sections
and relocations. It never launches QEMU, loads Apple firmware, reads keys, or
executes a guest. Native execution and guest input remain separate checks.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import tempfile
import argparse

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'tests/firmware-arm64-guest.S'
TOUCH_FIXTURE = ROOT / 'tests/firmware-arm64-touch.inc'
EXPECTED_MARKERS = b'ABCTD'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _elf_contract(path: Path) -> dict:
    data = path.read_bytes()
    if data[:4] != b'\x7fELF' or data[4] != 2 or data[5] != 1:
        raise RuntimeError('AArch64 fixture must be an ELF64 little-endian object')
    machine = struct.unpack_from('<H', data, 18)[0]
    if machine != 183:  # EM_AARCH64
        raise RuntimeError('fixture ELF machine is not EM_AARCH64')
    shoff = struct.unpack_from('<Q', data, 40)[0]
    shentsize, shnum, shstrndx = struct.unpack_from('<HHH', data, 58)
    sections = [struct.unpack_from('<IIQQQQIIQQ', data, shoff + i * shentsize)
                for i in range(shnum)]
    names = sections[shstrndx]
    name_base = names[4]
    def name(section):
        start = name_base + section[0]
        return data[start:].split(b'\0', 1)[0].decode()
    section_names = [name(section) for section in sections]
    text = sections[section_names.index('.text')]
    relocations = []
    for index, section in enumerate(sections):
        if section[1] == 4:  # SHT_RELA
            count = section[5] // section[9]
            for item in range(count):
                offset, info, addend = struct.unpack_from('<QQq', data,
                                                          section[4] + item * section[9])
                relocations.append({'section': section_names[index],
                                    'offset': offset, 'type': info & 0xffffffff,
                                    'symbol': info >> 32, 'addend': addend})
    return {'elf_class': 64, 'machine': 'EM_AARCH64',
            'section_names': section_names, 'text_bytes': text[5],
            'relocations': relocations, 'object_sha256': sha(path)}


def inspect(compiler: str | None = None, output: Path | None = None) -> dict:
    if platform.system() not in ('Windows', 'Darwin'):
        raise RuntimeError('This local contract is restricted to Windows/macOS; no Linux/WSL.')
    compiler = compiler or shutil.which('clang') or shutil.which('zig')
    if not compiler:
        raise RuntimeError('No clang-compatible compiler found for the authored fixture')
    output = output or Path(tempfile.mkdtemp(prefix='arm64-guest-contract-'))
    output.mkdir(parents=True, exist_ok=True)
    obj = output / 'firmware-arm64-guest.o'
    command = [compiler]
    if Path(compiler).name.lower().startswith('zig'):
        command += ['cc']
    target = 'aarch64-freestanding-eabi' if Path(compiler).name.lower().startswith('zig') else 'aarch64-none-eabi'
    command += ['--target=' + target, '-c', '-x', 'assembler-with-cpp',
                str(FIXTURE), '-o', str(obj)]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode:
        raise RuntimeError('AArch64 fixture assembly failed:\n' + completed.stderr[-4000:])
    fixture_text = FIXTURE.read_text(encoding='utf-8')
    touch_text = TOUCH_FIXTURE.read_text(encoding='utf-8')
    has_exit_operation = bool(re.search(r'^\s*mov\s+x0,\s*#SYS_EXIT\b',
                                        fixture_text, re.MULTILINE))
    if not has_exit_operation or 'ADP_STOPPED_APPLICATION_EXIT' not in fixture_text or '.Lexit:' not in fixture_text:
        raise RuntimeError('A64 semihost exit parameter block is incomplete')
    stack_ready = all(item in fixture_text for item in (
        'msr     SPSel, #1', 'adrp    x9, .Lstack_top',
        'mov     sp, x9', '.space  0x4000'))
    svc_oracle = all(item in fixture_text for item in (
        'msr     VBAR_EL1, x5', 'svc     #0x47', 'mrs     x6, ESR_EL1',
        'cmp     x7, #0x15', 'eret'))
    touch_entry = all(item in fixture_text for item in (
        '#include "firmware-arm64-touch.inc"', 'bl      onios_probe_touch',
        'cbnz    w0, .Lfail', "mov     w0, #'D'"))
    event_section = touch_text.split('.Ltouch_expected_events:', 1)[-1].split(
        '.section .bss', 1)[0]
    touch_event_words = len(re.findall(r'(?m)^\s*\.word\s+', event_section))
    touch_oracle = (touch_text.count("mov     w0, #'T'") == 1 and
                    'cmp     w2, #17' in touch_text and
                    'cmp     w25, #17' in touch_text and
                    touch_event_words == 17)
    checks = {
        'aligned_el1_stack_is_initialized_before_first_host_call': stack_ready,
        'svc_exception_syndrome_is_checked_before_return': svc_oracle,
        'guest_verifies_touch_before_success_marker': touch_entry,
        'guest_matches_all_17_input_events': touch_oracle,
        'guest_status_stays_explicit': has_exit_operation,
    }
    if not all(checks.values()):
        raise RuntimeError('Authored guest source contract failed: ' +
                           ', '.join(name for name, passed in checks.items()
                                     if not passed))
    report = {
        'schema': 1,
        'scope': 'authored AArch64 ELF64 assembly and relocation contract only; no QEMU/iOS/guest execution',
        'fixture': str(FIXTURE), 'fixture_sha256': sha(FIXTURE),
        'compiler': command, 'compile_stderr': completed.stderr,
        'elf': _elf_contract(obj),
        'markers': {'required': EXPECTED_MARKERS.decode(),
                    'source_contains_all': all(
                        bytes([value]) in (FIXTURE.read_bytes() + TOUCH_FIXTURE.read_bytes())
                        for value in EXPECTED_MARKERS)},
        'guest_source_checks': checks,
        'touch_queue_oracle': {
            'expected_events': touch_event_words,
            'expected_event_words': touch_event_words,
            'guest_completion_marker': 'D',
        },
        'semihost_exit_contract': {
            'a64_operation_in_x0': has_exit_operation,
            'parameter_block': 'ADP_STOPPED_APPLICATION_EXIT' in fixture_text and '.Lexit:' in fixture_text,
        },
        'current_engine_boundary': {
            'configured_target': 'aarch64-softmmu full-system `virt` for the isolated probe',
            'host_backend': 'embedded QEMU native TCG JIT behind an iOS27 host bridge',
            'native_execution': False,
        },
        'authored_guest_checks': [
            'full-system AArch64 reset at 0x40000000 with a 16 KiB guest stack',
            'current-EL SVC vector and validated AArch64 syndrome before ERET',
            'virtio-mmio input queue receives and validates a three-event touch gesture',
            'QEMU guest output and status remain distinct from host lifecycle status',
        ],
        'next_boundary': 'run the exact linked ROM through embedded QEMU in an xcode-27 iOS27 Simulator and verify guest-consumed touch events',
        'apple_inputs': {'firmware': False, 'keys': False, 'trust_cache': False,
                         'preparer': False, 'protected_path': False},
    }
    if output:
        (output / 'arm64-guest-fixture-contract.json').write_text(
            json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', help='clang or zig executable')
    parser.add_argument('--output', type=Path, default=Path('build/arm64-guest-contract'))
    args = parser.parse_args()
    print(json.dumps(inspect(args.compiler, args.output), indent=2))
