#!/usr/bin/env python3
"""Check the actual TCTI host gadgets without firmware, guest tools, or an IPA.

Native execution requires the Xcode 27 Apple arm64 host. --prepare-only is a
Windows/macOS source check and never substitutes for native or guest testing.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def run(args, cwd=None, capture=False):
    return subprocess.run(list(map(str, args)), cwd=cwd, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='disposable, unpatched pinned QEMU checkout')
    parser.add_argument('--work', type=Path,
                        default=Path('D:/OldNewiOS/outputs/firmware-research/tcti-cpu-check'))
    parser.add_argument('--prepare-only', action='store_true')
    args = parser.parse_args()
    if platform.system() not in ('Windows', 'Darwin'):
        raise SystemExit('Only Windows source checks and Xcode 27 native checks are in scope.')
    if args.prepare_only:
        if args.source is None:
            raise SystemExit('--prepare-only requires an explicit disposable --source checkout.')
        xcode = sdk = None
    else:
        if platform.system() != 'Darwin' or platform.machine().lower() not in ('arm64', 'aarch64'):
            raise SystemExit('Native gadget execution requires an Xcode 27 Apple arm64 host.')
        xcode = run(['xcodebuild', '-version'], capture=True).strip()
        sdk = run(['xcrun', '--sdk', 'iphoneos', '--show-sdk-version'], capture=True).strip()
        if not xcode.startswith('Xcode 27.') or not sdk.startswith('27.'):
            raise SystemExit('Xcode 27 and the iPhoneOS 27 SDK are required.')
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    lock = json.loads((ROOT / 'firmware/sources.json').read_text(encoding='utf-8'))
    vendor = ROOT / 'firmware/engine/tcti/aarch64-tcti'
    for name, expected in lock['tcti']['files_sha256'].items():
        actual = hashlib.sha256((vendor / name).read_bytes().replace(b'\r\n', b'\n')).hexdigest()
        if actual != expected:
            raise RuntimeError('Pinned TCTI vendor hash mismatch: ' + name)
    source = args.source.resolve() if args.source else Path(tempfile.mkdtemp(prefix='qemu-', dir=work))
    if args.source is None:
        run(['git', 'init', source])
        run(['git', '-C', source, 'fetch', '--depth=1', lock['qemu']['repository'], lock['qemu']['commit']])
        run(['git', '-C', source, 'checkout', '--detach', 'FETCH_HEAD'])
    actual_commit = run(['git', '-C', source, 'rev-parse', 'HEAD'], capture=True).strip()
    if actual_commit != lock['qemu']['commit']:
        raise RuntimeError('CPU check requires the exact pinned QEMU commit.')
    if run(['git', '-C', source, 'status', '--porcelain', '--untracked-files=no'], capture=True).strip():
        raise RuntimeError('CPU check requires a clean disposable QEMU checkout.')
    from patch_engine import patch_tcti
    backend = patch_tcti(source, ROOT)
    from tcti_native_contracts import (prepare_tcti_native_contracts,
                                       run_tcti_native_contracts)
    if args.prepare_only:
        contracts = prepare_tcti_native_contracts(source, ROOT, work)
    else:
        contracts = run_tcti_native_contracts(source, ROOT, work, dict(os.environ))
    report = dict(source_commit=run(['git', '-C', ROOT, 'rev-parse', 'HEAD'], capture=True).strip(),
                  qemu_commit=actual_commit, xcode=xcode, iphoneos_sdk=sdk,
                  native_execution=not args.prepare_only, tcti_backend=backend,
                  contracts=contracts, guest_code_executed=False,
                  guest_boot_tested=False, ipa_built=False)
    destination = work / 'cpu-check.json'
    destination.write_text(json.dumps(report, indent=2, default=str) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2, default=str), flush=True)


if __name__ == '__main__':
    main()
