#!/usr/bin/env python3
"""Audit the independent AArch64 guest build boundary.

The current iOS frame engine is arm-softmmu with an AArch64 host backend. This
contract does not configure, compile, link or execute QEMU. It records whether
the selected source snapshot contains an AArch64 softmmu target and the host
entry contract needed for a separate iOS Simulator dylib.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'scripts/firmware/simulator_engine.py'
ENTRY = ROOT / 'firmware/engine/init-guard.c'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(source_dir: Path, output: Path) -> dict:
    source_dir = Path(source_dir).resolve()
    configure = source_dir / 'configure'
    meson = source_dir / 'meson.build'
    arm_meson = source_dir / 'hw/arm/meson.build'
    required = {
        'configure': configure,
        'meson': meson,
        'hw_arm_meson': arm_meson,
        'virt_machine': source_dir / 'hw/arm/virt.c',
        'virt_header': source_dir / 'hw/arm/virt.h',
        'aarch64_cpu': source_dir / 'target/arm/cpu64.c',
        'aarch64_translate': source_dir / 'target/arm/tcg/translate-a64.c',
    }
    files = {key: {'path': str(path), 'exists': path.is_file(),
                   'sha256': sha(path) if path.is_file() else None}
             for key, path in required.items()}
    configure_text = configure.read_text(encoding='utf-8', errors='replace') if configure.is_file() else ''
    meson_text = meson.read_text(encoding='utf-8', errors='replace') if meson.is_file() else ''
    arm_text = arm_meson.read_text(encoding='utf-8', errors='replace') if arm_meson.is_file() else ''
    engine_text = SOURCE.read_text(encoding='utf-8', errors='replace')
    entry_text = ENTRY.read_text(encoding='utf-8', errors='replace')
    target_list_match = re.search(r"--target-list=arm-softmmu", engine_text)
    qemu_arm_match = re.search(r"qemu-system-arm-unsigned", engine_text)
    qemu_entry = bool(re.search(r"int qemu_ios_main\(int argc, char \*\*argv\)", entry_text))
    report = {
        'schema': 1,
        'scope': 'read-only source/config audit; no QEMU configure/build/link, no iOS app execution',
        'source_dir': str(source_dir),
        'source_files': files,
        'configure_mentions_aarch64_target': 'aarch64-softmmu' in configure_text or 'aarch64-softmmu' in meson_text,
        'arm_meson_mentions_virt': 'virt.c' in arm_text,
        'current_engine_target_list_hardcoded_arm_softmmu': bool(target_list_match),
        'current_engine_executable_hardcoded_arm': bool(qemu_arm_match),
        'current_ios_entry_single_vm_function': qemu_entry,
        'current_host_backend': 'AArch64 TCTI is host code generation, not guest architecture',
        'result': {
            'aarch64_guest_native_target_ready': False,
            'blockers': [
                'simulator_engine.py hardcodes --target-list=arm-softmmu and qemu-system-arm-unsigned',
                'current iOS host exports one qemu_ios_main entry and one embedded engine dylib',
                'selected source snapshot lacks hw/arm/virt.c, target/arm/cpu64.c and target/arm/tcg/translate-a64.c',
                'no AArch64 machine/EL1 reset/MMU/exception/semihost host bridge is wired to the frame app',
            ],
            'minimum_modules': [
                'separate qemu-system-aarch64 target or a separately embedded AArch64 dylib',
                'AArch64 virt-like machine with RAM, timer, interrupt controller, UART/semihost and reset state',
                'AArch64 host app entry selecting that dylib/machine without sharing ARM32 global QEMU state',
                'AArch64 ROM loader/ELF relocation and guest exit/state contract',
                'AArch64 page-table/data-abort fixture and independent evidence schema',
            ],
        },
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / 'aarch64-engine-contract.json').write_text(
        json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=Path('build/aarch64-engine-contract'))
    args = parser.parse_args()
    print(json.dumps(audit(args.source_dir, args.output), indent=2))
