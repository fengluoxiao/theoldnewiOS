#!/usr/bin/env python3
"""Build pinned QEMU's native qemu-io and read a synthetic LZFSE UDIF image.

This is a plaintext format smoke test on an Xcode 27 macOS runner. It validates
the pinned QEMU DMG block driver and the pinned LZFSE decoder against an
authored one-sector image. It does not access Apple firmware or key services,
and it does not claim guest boot or iOS Simulator/device behavior.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / 'firmware/sources.json').read_text(encoding='utf-8'))
QEMU_LOCK = LOCK['modern_aarch64_qemu']
LZFSE_LOCK = json.loads((ROOT / 'firmware/dependencies.json').read_text(
    encoding='utf-8'))['sources']['lzfse']
LZFSE_SOURCES = (
    'lzfse_decode.c', 'lzfse_decode_base.c', 'lzfse_encode.c',
    'lzfse_encode_base.c', 'lzfse_fse.c', 'lzvn_decode_base.c',
    'lzvn_encode_base.c',
)
ULFO = 0x80000007
SECTOR_SIZE = 512
TEST_BYTE = 0xA5


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def create_synthetic_udif(compressed_payload: bytes) -> bytes:
    """Create a minimal UDIF with one ULFO/LZFSE sector and an XML MISH table."""
    if not compressed_payload:
        raise ValueError('LZFSE payload must not be empty')
    mish = bytearray(244)  # 204-byte MISH header + one 40-byte chunk entry
    mish[0:4] = b'mish'
    mish[8:16] = (0).to_bytes(8, 'big')        # output sector base
    mish[0x18:0x20] = (0).to_bytes(8, 'big')   # data-fork base
    entry = 204
    mish[entry:entry + 4] = ULFO.to_bytes(4, 'big')
    mish[entry + 8:entry + 16] = (0).to_bytes(8, 'big')
    mish[entry + 16:entry + 24] = (1).to_bytes(8, 'big')
    mish[entry + 24:entry + 32] = (0).to_bytes(8, 'big')
    mish[entry + 32:entry + 40] = len(compressed_payload).to_bytes(8, 'big')

    plist = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<plist version="1.0"><dict><key>blkx</key><array><dict>'
             '<key>Data</key><data>' + base64.b64encode(mish).decode('ascii') +
             '</data></dict></array></dict></plist>\n').encode('ascii')
    plist_offset = len(compressed_payload)
    trailer = bytearray(512)
    trailer[0:4] = b'koly'
    trailer[0x18:0x20] = (0).to_bytes(8, 'big')  # DataForkOffset
    trailer[0x28:0x30] = (0).to_bytes(8, 'big')  # RsrcForkOffset
    trailer[0x30:0x38] = (0).to_bytes(8, 'big')  # RsrcForkLength
    trailer[0xD8:0xE0] = plist_offset.to_bytes(8, 'big')
    trailer[0xE0:0xE8] = len(plist).to_bytes(8, 'big')
    trailer[0x1EC:0x1F4] = (1).to_bytes(8, 'big')  # one 512-byte sector
    return compressed_payload + plist + trailer


def validate_synthetic_udif(data: bytes, expected_compressed: bytes | None = None) -> dict:
    if len(data) < 512 or data[-512:-508] != b'koly':
        raise RuntimeError('Synthetic UDIF has no terminal koly trailer')
    trailer = data[-512:]
    plist_offset = int.from_bytes(trailer[0xD8:0xE0], 'big')
    plist_length = int.from_bytes(trailer[0xE0:0xE8], 'big')
    if plist_offset + plist_length != len(data) - 512:
        raise RuntimeError('Synthetic UDIF XML plist extent is inconsistent')
    plist = data[plist_offset:plist_offset + plist_length]
    start, end = plist.find(b'<data>'), plist.find(b'</data>')
    if start < 0 or end <= start:
        raise RuntimeError('Synthetic UDIF has no XML MISH data element')
    mish = base64.b64decode(plist[start + 6:end], validate=True)
    if len(mish) != 244 or mish[:4] != b'mish':
        raise RuntimeError('Synthetic UDIF MISH header/entry size is invalid')
    entry = mish[204:]
    chunk_type = int.from_bytes(entry[:4], 'big')
    sectors = int.from_bytes(entry[16:24], 'big')
    chunk_offset = int.from_bytes(entry[24:32], 'big')
    chunk_length = int.from_bytes(entry[32:40], 'big')
    if chunk_type != ULFO or sectors != 1 or chunk_offset != 0:
        raise RuntimeError('Synthetic UDIF does not describe one LZFSE sector')
    if chunk_length != plist_offset or chunk_offset + chunk_length > len(data):
        raise RuntimeError('Synthetic UDIF compressed data extent is invalid')
    if int.from_bytes(trailer[0x1EC:0x1F4], 'big') != 1:
        raise RuntimeError('Synthetic UDIF sector count is invalid')
    compressed = data[chunk_offset:chunk_offset + chunk_length]
    if expected_compressed is not None and compressed != expected_compressed:
        raise RuntimeError('Synthetic UDIF compressed payload changed')
    return {'format': 'UDIF', 'trailer': 'koly', 'chunk': 'ULFO/LZFSE',
            'sectors': sectors, 'payload_bytes': len(compressed),
            'plist_offset': plist_offset, 'plist_bytes': plist_length}


def run(args, cwd: Path, env: dict, log: Path, timeout: int = 3600) -> str:
    log.parent.mkdir(parents=True, exist_ok=True)
    result = subprocess.run([str(item) for item in args], cwd=cwd, env=env,
                            capture_output=True, text=True, check=False,
                            timeout=timeout)
    output = (result.stdout or '') + (result.stderr or '')
    log.write_text(output, encoding='utf-8')
    if result.returncode:
        raise RuntimeError('command failed (%d): %s\n%s' %
                           (result.returncode, ' '.join(map(str, args)), output[-6000:]))
    return result.stdout


def build_native_lzfse(source: Path, work: Path, env: dict, clang: str, ar: str) -> tuple[Path, Path]:
    build = work / 'lzfse-native'
    object_dir = build / 'objects'
    include = build / 'include'
    lib = build / 'lib'
    for path in (object_dir, include, lib):
        path.mkdir(parents=True, exist_ok=True)
    objects = []
    flags = ['-O2', '-DNDEBUG', '-std=c99', '-fPIC', '-fvisibility=hidden',
             '-I' + str(source / 'src')]
    for name in LZFSE_SOURCES:
        src = source / 'src' / name
        if not src.is_file():
            raise RuntimeError('Pinned LZFSE source is missing: ' + name)
        obj = object_dir / (name + '.o')
        run([clang, *flags, '-c', src, '-o', obj], work, env,
            work / 'logs' / ('native-lzfse-' + name + '.log'))
        objects.append(obj)
    archive = lib / 'liblzfse.a'
    run([ar, 'crs', archive, *objects], work, env, work / 'logs/native-lzfse-ar.log')
    shutil.copy2(source / 'src/lzfse.h', include / 'lzfse.h')
    cli = build / 'lzfse'
    run([clang, *flags, *[source / 'src' / name for name in LZFSE_SOURCES],
         source / 'src/lzfse_main.c', '-o', cli], work, env,
        work / 'logs/native-lzfse-cli.log')
    return archive, cli


def configure_host_qemu(source: Path, work: Path, env: dict, sdk: str,
                        clang: str, lzfse_prefix: Path) -> Path:
    cxx = shutil.which('clang++')
    if not cxx:
        raise RuntimeError('Xcode 27 clang++ was not found on PATH')
    build = work / 'qemu-native-build'
    if build.exists():
        shutil.rmtree(build)
    build.mkdir(parents=True, exist_ok=True)
    include_flag = '-I' + str(lzfse_prefix / 'include')
    library_flag = '-L' + str(lzfse_prefix / 'lib')
    configure = [source / 'configure', '--target-list=aarch64-softmmu', '--cpu=aarch64',
                 '--cross-prefix=', '--python=' + sys.executable,
                 '--cc=' + clang, '--cxx=' + cxx,
                 '--extra-cflags=' + include_flag,
                 '--extra-cxxflags=' + include_flag,
                 '--extra-ldflags=' + library_flag,
                 '--enable-tcg', '--enable-pixman', '--without-default-devices',
                 '--with-devices-aarch64=onfw-vresearch101',
                 '--without-default-features', '--disable-docs',
                 '--disable-guest-agent', '--disable-plugins', '--disable-hvf',
                 '--disable-cocoa', '--disable-slirp', '--disable-rust',
                 '--disable-modules', '--enable-fdt=internal', '--audio-drv-list=',
                 '--disable-werror']
    env = dict(env, SDKROOT=sdk, CC=clang, CXX=cxx,
               CPPFLAGS=include_flag, LDFLAGS=library_flag)
    run(configure, build, env, work / 'logs/qemu-configure.log', timeout=1800)
    meson = shutil.which('meson')
    ninja = shutil.which('ninja')
    if not meson or not ninja:
        raise RuntimeError('Xcode 27 smoke test requires Meson and Ninja')
    run([meson, 'configure', build, '-Dtools=enabled', '-Ddmg=enabled',
         '-Dlzfse=enabled', '-Doptimization=2'], work, env,
        work / 'logs/qemu-meson-configure.log')
    run([ninja, '-C', build, 'reconfigure'], work, env,
        work / 'logs/qemu-reconfigure.log')
    options = json.loads(run([meson, 'introspect', '--buildoptions', build], work,
                             env, work / 'logs/qemu-build-options.log'))
    values = {item.get('name'): item.get('value') for item in options
              if isinstance(item, dict)}
    if any(values.get(name) != 'enabled' for name in ('dmg', 'lzfse', 'tools')):
        raise RuntimeError('Native QEMU smoke build did not enable tools/DMG/LZFSE: ' +
                           repr({name: values.get(name) for name in ('tools', 'dmg', 'lzfse')}))
    run([ninja, '-C', build, '-j', str(max(1, min(os.cpu_count() or 2, 8))), 'qemu-io'],
        work, env, work / 'logs/qemu-io-build.log', timeout=3600)
    commands = run([ninja, '-C', build, '-t', 'commands', 'qemu-io'], work, env,
                   work / 'logs/qemu-io-commands.log')
    missing = [name for name in ('block/dmg.c', 'block/dmg-lzfse.c') if name not in commands]
    if missing:
        raise RuntimeError('Native qemu-io link closure omits source(s): ' + ', '.join(missing))
    return build / 'qemu-io'


def smoke(work: Path, evidence: Path, qemu_source: Path, lzfse_source: Path) -> dict:
    if platform.system() != 'Darwin':
        raise RuntimeError('Synthetic UDIF block smoke requires an Xcode 27 macOS host')
    qemu_source, lzfse_source = qemu_source.resolve(), lzfse_source.resolve()
    if not qemu_source.is_dir() or not lzfse_source.is_dir():
        raise RuntimeError('Pinned QEMU/LZFSE sources must be prepared before the UDIF smoke')
    work, evidence = work.resolve(), evidence.resolve()
    work.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)
    clang = subprocess.check_output(['xcrun', '--sdk', 'macosx', '--find', 'clang'], text=True).strip()
    sdk = subprocess.check_output(['xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip()
    ar = subprocess.check_output(['xcrun', '--sdk', 'macosx', '--find', 'ar'], text=True).strip()
    env = dict(os.environ)
    env.update(SDKROOT=sdk, CC=clang, AR=ar)
    native_archive, lzfse_cli = build_native_lzfse(lzfse_source, work, env, clang, ar)
    fixture_root = work / 'fixtures'
    fixture_root.mkdir(exist_ok=True)
    raw = fixture_root / 'sector.raw'
    raw.write_bytes(bytes((TEST_BYTE,)) * SECTOR_SIZE)
    compressed = fixture_root / 'sector.lzfse'
    run([lzfse_cli, '-encode', '-i', raw, '-o', compressed], work, env,
        work / 'logs/lzfse-encode.log')
    image = create_synthetic_udif(compressed.read_bytes())
    fixture = fixture_root / 'synthetic-lzfse.dmg'
    fixture.write_bytes(image)
    fixture_contract = validate_synthetic_udif(image, compressed.read_bytes())
    qemu_io = configure_host_qemu(qemu_source, work, env, sdk, clang,
                                  native_archive.parent.parent)
    check = run([qemu_io, '-f', 'dmg', '-c',
                 'read -P %d 0 %d' % (TEST_BYTE, SECTOR_SIZE), fixture],
                work, env, work / 'logs/qemu-io-read.log', timeout=120)
    report = {
        'schema': 1,
        'status': 'PASS: pinned QEMU qemu-io read one LZFSE-compressed UDIF sector',
        'qemu': {'repository': QEMU_LOCK['repository'], 'commit': QEMU_LOCK['commit'],
                 'qemu_io_sha256': sha(qemu_io)},
        'lzfse': {'version': LZFSE_LOCK['version'], 'sha256': LZFSE_LOCK['sha256'],
                  'native_archive_sha256': sha(native_archive),
                  'cli_sha256': sha(lzfse_cli)},
        'fixture': {'path': str(fixture), 'sha256': sha(fixture), 'size': fixture.stat().st_size,
                    **fixture_contract},
        'read_check': {'command': ['qemu-io', '-f', 'dmg', '-c',
                                   'read -P %d 0 %d' % (TEST_BYTE, SECTOR_SIZE),
                                   str(fixture)],
                       'expected_byte': TEST_BYTE, 'bytes': SECTOR_SIZE,
                       'exit_status': 0, 'output': check.strip()},
        'apple_firmware_accessed': False,
        'guest_boot': False,
        'ios_simulator_or_device_behavior': False,
    }
    (evidence / 'synthetic-lzfse-udif-smoke.json').write_text(
        json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--qemu-source', type=Path, required=True)
    parser.add_argument('--lzfse-source', type=Path, required=True)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--evidence', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(smoke(args.work, args.evidence, args.qemu_source,
                           args.lzfse_source), indent=2))
