#!/usr/bin/env python3
"""Static contract for the authored AArch64 M0 guest ROM.

This checker compiles only the authored assembly and inspects its ELF sections
and relocations. It never launches QEMU, loads Apple firmware, reads keys, or
executes a guest. The current frame engine is arm-softmmu/ARM32; a native run
requires a separately built qemu-system-aarch64 machine target.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import platform
import shutil
import struct
import subprocess
import tempfile
import argparse

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / 'tests/firmware-arm64-guest.S'
EXPECTED_MARKERS = b'ABC'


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
    if 'mov x0, #SYS_EXIT' not in fixture_text or 'ADP_STOPPED_APPLICATION_EXIT' not in fixture_text or '.Lexit:' not in fixture_text:
        raise RuntimeError('A64 semihost exit parameter block is incomplete')
    report = {
        'schema': 1,
        'scope': 'authored AArch64 ELF64 assembly and relocation contract only; no QEMU/iOS/guest execution',
        'fixture': str(FIXTURE), 'fixture_sha256': sha(FIXTURE),
        'compiler': command, 'compile_stderr': completed.stderr,
        'elf': _elf_contract(obj),
        'markers': {'required': EXPECTED_MARKERS.decode(),
                    'source_contains_all': all(bytes([value]) in FIXTURE.read_bytes()
                                               for value in EXPECTED_MARKERS)},
        'semihost_exit_contract': {
            'a64_operation_in_x0': 'mov x0, #SYS_EXIT' in fixture_text,
            'parameter_block': 'ADP_STOPPED_APPLICATION_EXIT' in fixture_text and '.Lexit:' in fixture_text,
        },
        'current_engine_boundary': {
            'configured_target': 'arm-softmmu',
            'current_authored_roms': 'ARMv6/ARM1176 and Cortex-A8 32-bit',
            'host_backend': 'AArch64 TCTI is a host execution backend, not an AArch64 guest machine',
            'native_execution': False,
        },
        'required_future_modules': [
            'qemu-system-aarch64 build target and an AArch64 machine model',
            'AArch64 reset/EL1 CPU state, exception vectors, and guest RAM map',
            'AArch64 semihost or test-console device with explicit exit status',
            'guest page-table/MMU model for 4K or 16K granules and synchronous aborts',
            'iOS27 Simulator host bridge that distinguishes guest exit from screenshot/UI completion',
        ],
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
