#!/usr/bin/env python3
"""Build the pinned standalone qemu-system-aarch64 target on Xcode27.

This is an independent build-only milestone. It does not patch the engine,
link an iOS app dylib, execute QEMU, load Apple firmware, read keys, or invoke
the product firmware builder/preparer.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import time
import os

ROOT = Path(__file__).resolve().parents[2]
MODERN_QEMU_LOCK = json.loads((ROOT / 'firmware/sources.json').read_text(encoding='utf-8'))['modern_aarch64_qemu']
QEMU_URL = MODERN_QEMU_LOCK['repository']
QEMU_COMMIT = MODERN_QEMU_LOCK['commit']
PATCH_SCRIPT = Path(__file__).with_name('patch_qemu_stikjit_universal.py')
VRESEARCH_CONFIG = (ROOT / 'scripts/firmware/vresearch101.devices.mak').read_text(encoding='utf-8')


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tci_config_evidence(path: Path) -> dict:
    enabled = set(re.findall(
        r'(?m)^[ \t]*#[ \t]*define[ \t]+(CONFIG_\w+)(?:[ \t]+1)?[ \t]*(?://[^\n]*)?$',
        path.read_text(encoding='utf-8'),
    ))
    if not {'CONFIG_TCG', 'CONFIG_TCG_INTERPRETER'} <= enabled or enabled & {
        'CONFIG_HVF', 'CONFIG_KVM', 'CONFIG_TCG_THREADED_INTERPRETER',
    }:
        raise RuntimeError('Expected the standalone TCG interpreter with no hardware accelerator')
    return {'name': 'tci', 'config_host_sha256': sha(path)}


def run(args, cwd: Path, log: Path, timeout: int = 3600) -> str:
    args = [str(x) for x in args]
    log.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    result = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True,
                            timeout=timeout, check=False)
    log.write_text(result.stdout, encoding='utf-8')
    if result.returncode:
        raise RuntimeError('command failed (%d), see %s\n%s' %
                           (result.returncode, log, result.stdout[-5000:]))
    return result.stdout


def build(work: Path, evidence: Path, *, tcg_interpreter: bool = False) -> dict:
    if platform.system() != 'Darwin' or platform.machine().lower() not in ('arm64', 'aarch64'):
        raise RuntimeError('The AArch64 target build requires an Xcode27 Apple arm64 host')
    # The pinned QEMU tree still contains its legacy macOS Apple-GFX source.
    # Xcode27 marks those pre-macOS-27 APIs unavailable when the deployment
    # target defaults to 27. Build this standalone target against macOS 26 SDK
    # availability so the source can be compiled; this does not alter the iOS27
    # app target and does not execute the legacy display backend.
    os.environ['MACOSX_DEPLOYMENT_TARGET'] = '26.0'
    work, evidence = work.resolve(), evidence.resolve()
    work.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)
    source = work / 'qemu-source'
    build_dir = work / 'qemu-build'
    if not source.exists():
        run(['git', 'clone', '--no-checkout', QEMU_URL, source], work,
            evidence / 'git-clone.log', 1800)
    run(['git', 'fetch', '--depth', '1', 'origin', QEMU_COMMIT], source,
        evidence / 'git-fetch.log', 1800)
    run(['git', 'checkout', '--force', QEMU_COMMIT], source,
        evidence / 'git-checkout.log', 120)
    actual = run(['git', 'rev-parse', 'HEAD'], source, evidence / 'git-rev-parse.log', 60).strip()
    if actual != QEMU_COMMIT:
        raise RuntimeError('Pinned QEMU commit mismatch: ' + actual)
    device_config = source / 'configs/devices/arm-softmmu/onfw-vresearch101.mak'
    device_config.parent.mkdir(parents=True, exist_ok=True)
    device_config.write_text(VRESEARCH_CONFIG, encoding='utf-8')
    aarch64_device_config = source / 'configs/devices/aarch64-softmmu/onfw-vresearch101.mak'
    aarch64_device_config.parent.mkdir(parents=True, exist_ok=True)
    aarch64_device_config.write_text(VRESEARCH_CONFIG, encoding='utf-8')
    patch_report = evidence / 'stikjit-universal-patch.json'
    if not tcg_interpreter:
        run(['python3', PATCH_SCRIPT, source / 'tcg/region.c', '--output', patch_report],
            work, evidence / 'stikjit-universal-patch.log', 120)
    # The pinned QEMU configure refuses --disable-download until every Meson
    # subproject has been materialized. Download only the pinned public build
    # dependencies from this checkout; this is still an independent target
    # build and never touches firmware, keys, product sources or an app.
    run(['meson', 'subprojects', 'download'], source,
        evidence / 'meson-subprojects-download.log', 1800)
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir()
    openssl_prefix = subprocess.run(['brew', '--prefix', 'openssl@3'],
                                    capture_output=True, text=True, check=True,
                                    timeout=30).stdout.strip()
    extra_cflags = '-O2 -mmacosx-version-min=26.0 -I%s/include' % openssl_prefix
    extra_ldflags = '-L%s/lib -lcrypto' % openssl_prefix
    configure = [source / 'configure', '--target-list=aarch64-softmmu',
                 '--cpu=aarch64', '--enable-tcg', '--disable-werror',
                 '--disable-docs', '--disable-slirp', '--disable-guest-agent',
                 '--disable-hvf', '--disable-cocoa', '--disable-plugins',
                 '--disable-rust', '--disable-modules',
                 '--without-default-devices', '--with-devices-arm=onfw-vresearch101',
                 '--with-devices-aarch64=onfw-vresearch101',
                 '-Dpvg=disabled',
                 '--enable-fdt=internal', '--audio-drv-list=',
                 '--extra-cflags=' + extra_cflags,
                 '--extra-cxxflags=' + extra_cflags,
                 '--extra-objcflags=' + extra_cflags,
                 '--extra-ldflags=' + extra_ldflags]
    if tcg_interpreter:
        configure.append('--enable-tcg-interpreter')
    run(configure, build_dir, evidence / 'configure-aarch64.log', 1800)
    tci_config = None
    if tcg_interpreter:
        tci_config = tci_config_evidence(build_dir / 'config-host.h')
        shutil.copyfile(build_dir / 'config-host.h', evidence / 'config-host.h')
    run(['ninja', '-C', build_dir, 'qemu-system-aarch64'], build_dir,
        evidence / 'ninja-aarch64.log', 3600)
    actual_devices = (build_dir / 'aarch64-softmmu-config-devices.h').read_text(encoding='utf-8')
    if '#define CONFIG_VRESEARCH101 1' not in actual_devices:
        raise RuntimeError('The standalone aarch64-softmmu target omits CONFIG_VRESEARCH101')
    if '#define CONFIG_ARM_VIRT 1' not in actual_devices:
        raise RuntimeError('The standalone aarch64-softmmu target omits CONFIG_ARM_VIRT')
    binary = build_dir / 'qemu-system-aarch64'
    if not binary.is_file():
        raise RuntimeError('qemu-system-aarch64 was not produced')
    file_output = run(['file', binary], build_dir, evidence / 'file-aarch64.log', 60).strip()
    otool_output = run(['otool', '-hv', binary], build_dir,
                       evidence / 'otool-header-aarch64.log', 60)
    if 'Mach-O' not in file_output or 'arm64' not in file_output:
        raise RuntimeError('AArch64 build is not an arm64 Mach-O: ' + file_output)
    # Keep the embedded-library boundary explicit.  QEMU build layouts differ
    # between revisions, so discover archive targets without making a guessed
    # target name a false success condition.  This does not link an iOS app.
    target_listing = run(['ninja', '-C', build_dir, '-t', 'targets'], build_dir,
                         evidence / 'ninja-targets.log', 120)
    archive_targets = []
    for line in target_listing.splitlines():
        target = line.split(':', 1)[0].strip()
        if target.endswith('.a') and ('qemu' in target or 'aarch64' in target):
            archive_targets.append(target)
    embedded_archive = build_dir / 'libqemu-aarch64-softmmu.a'
    archive_built = False
    if 'libqemu-aarch64-softmmu.a' in archive_targets:
        run(['ninja', '-C', build_dir, 'libqemu-aarch64-softmmu.a'], build_dir,
            evidence / 'ninja-aarch64-archive.log', 3600)
        archive_built = embedded_archive.is_file()
    link_listing = run(['ninja', '-C', build_dir, '-t', 'commands', 'qemu-system-aarch64'],
                       build_dir, evidence / 'ninja-link-command.log', 120)
    link_line = next((line for line in reversed(link_listing.splitlines()) if line.strip()), '')
    link_args = shlex.split(link_line) if link_line else []
    main_objects = [arg for arg in link_args if arg.endswith('system_main.c.o') or arg.endswith('system/main.c.o')]
    if len(main_objects) != 1:
        raise RuntimeError('AArch64 link contract did not identify one system/main object: ' + repr(main_objects))
    report = {
        'schema': 1,
        'status': 'compiled-only; qemu not executed; no iOS app dylib linked',
        'scope': 'pinned vresearch101 qemu-system-aarch64 standalone target build on Xcode27',
        'qemu_repository': QEMU_URL, 'qemu_commit': actual,
        'guest_machine': MODERN_QEMU_LOCK['machine'],
        'guest_cpu_model': MODERN_QEMU_LOCK['cpu_model'],
        'selected_device_config': str(device_config),
        'selected_aarch64_device_config': str(aarch64_device_config),
        'actual_device_closure_contains_vresearch101': True,
        'guest_gpu_bridge_ready': False,
        'stikjit_universal_patch': (None if tcg_interpreter else
                                   json.loads(patch_report.read_text(encoding='utf-8'))),
        'tcg_backend': tci_config,
        'configure_command': list(map(str, configure)),
        'binary': {'path': str(binary), 'sha256': sha(binary),
                   'size': binary.stat().st_size, 'file': file_output},
        'embedded_archive_discovery': {
            'target_listing_sha256': hashlib.sha256(target_listing.encode()).hexdigest(),
            'archive_targets': archive_targets,
            'built': archive_built,
            'path': str(embedded_archive) if archive_built else None,
            'sha256': sha(embedded_archive) if archive_built else None,
            'reason': 'archive is an intermediate target only; it is not linked into an iOS app by this job',
        },
        'embedded_link_contract': {
            'link_command': link_args,
            'system_main_object': main_objects[0],
            'replacement': 'replace system/main.c with qemu-ios-entry.c + qemu-ios-ui.c and retain the AArch64 archive closure',
            'ios_dylib_built': False,
        },
        'mach_o_header': otool_output,
        'apple_inputs': {'firmware': False, 'keys': False, 'trust_cache': False,
                         'preparer': False, 'product_path': False},
        'guest_execution': False, 'ios_simulator_execution': False,
        'next_boundary': ('run the standalone authored SMP IRQ fixture' if tcg_interpreter else
                          'embed as a separate iOS27 Simulator dylib/host entry and run authored AArch64 ROM'),
    }
    (evidence / 'aarch64-engine-build.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, default=Path('build/aarch64-engine'))
    parser.add_argument('--evidence', type=Path, default=Path('build/aarch64-engine/evidence'))
    parser.add_argument('--tcg-interpreter', action='store_true',
                        help='Build an independent no-JIT standalone TCI engine for authored ELF tests')
    args = parser.parse_args()
    print(json.dumps(build(args.work, args.evidence, tcg_interpreter=args.tcg_interpreter), indent=2))
