#!/usr/bin/env python3
"""Static contract for the separate AArch64 iOS host entry.

This does not execute QEMU or compile an iOS app. It prevents the standalone
qemu-system-aarch64 CLI from being mistaken for an embeddable frame dylib.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTRY = ROOT / 'firmware/engine/init-guard.c'
IOS_ENTRY = ROOT / 'engine/contrib/ios-app/qemu-ios-entry.c'
AARCH64_ENTRY = ROOT / 'firmware/engine/aarch64_qemu_entry.c'
FRAME_HOST = ROOT / 'tests/firmware-frame-host.m'
ROM = ROOT / 'tests/firmware-arm64-guest.S'


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(output: Path) -> dict:
    entry = IOS_ENTRY.read_text(encoding='utf-8', errors='replace') if IOS_ENTRY.is_file() else ''
    aarch64_entry = AARCH64_ENTRY.read_text(encoding='utf-8', errors='replace')
    host = FRAME_HOST.read_text(encoding='utf-8', errors='replace')
    aarch64_checks = {
        'defines_qemu_ios_main': 'int qemu_ios_main(int argc, char **argv)' in aarch64_entry,
        'exports_bridge_binding': 'void qemu_ios_bind_host_bridge(' in aarch64_entry,
        'tcg_start_hook': 'void qemu_ios_guest_started_cpu(CPUState *cpu, uint64_t pc)' in aarch64_entry,
        'semihost_console_hook': 'void qemu_ios_guest_console_cpu(' in aarch64_entry,
        'serial_hook': 'void qemu_ios_guest_serial(uint8_t byte)' in aarch64_entry,
        'semihost_exit_hook': 'void qemu_ios_guest_exit_cpu(' in aarch64_entry,
        'display_input_ui_hooked': all(name in aarch64_entry for name in (
            'qemu_ios_ui_attach();', 'qemu_ios_ui_detach();')),
        'owns_qemu_init_loop_cleanup': all(name in aarch64_entry for name in
                                           ('qemu_init(', 'qemu_main_loop()', 'qemu_cleanup(')),
        'does_not_call_host_exit': re.search(r'(?m)^\s*exit\s*\(', aarch64_entry) is None,
        'does_not_link_standalone_qemu_executable': (
            'run([tc["ninja"], "-C", build_dir, "qemu-system-aarch64"]'
            not in (ROOT / 'scripts/firmware/aarch64_ios_device_build.py').read_text(
                encoding='utf-8', errors='replace')
        ),
    }
    report = {
        'schema': 1,
        'scope': 'static AArch64 host-entry/interface contract; no QEMU, iOS app or guest execution',
        'sources': {str(path.relative_to(ROOT)): {'sha256': sha(path) if path.is_file() else None, 'exists': path.is_file()}
                    for path in (ENTRY, IOS_ENTRY, AARCH64_ENTRY, FRAME_HOST, ROM)},
        'arm32_entry_contract': {
            'qemu_ios_main_declared': 'int qemu_ios_main(int argc, char **argv)' in ENTRY.read_text(errors='replace'),
            'ios_entry_defines_qemu_ios_main': 'int qemu_ios_main(int argc, char **argv)' in entry,
            'frame_host_calls_qemu_ios_main': 'qemu_ios_main(' in host,
            'frame_host_machine_is_arm32': 'iPod-Touch' in host,
        },
        'aarch64_entry_requirements': [
            'separate AArch64 host entry exported from the embedded target',
            'one VM per app launch and no shared ARM32 QEMU global state',
            'AArch64 machine/ROM argument builder with explicit ELF64 entry and RAM contract',
            'full-system mode where QEMU owns RAM/devices and accepts its first TCG PC',
            'semihost socket or console bridge with guest exit status and stream',
            'PL011 serial and semihost console forwarding to the bound host',
            'AArch64 display snapshot, touch/Home input and shutdown UI callbacks',
            'independent state/log schema; do not reuse ARM32 iPod machine fields',
        ],
        'aarch64_entry_checks': aarch64_checks,
        'implementation_ready': all(aarch64_checks.values()),
        'guest_execution_proven': False,
        'reason': ('The embedded AArch64 entry and QEMU->bridge hooks are present; '
                   'actual execution still requires an xcode-27 Simulator/device run.'),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=Path('build/aarch64-host-entry-contract/contract.json'))
    args = parser.parse_args()
    print(json.dumps(audit(args.output), indent=2))
