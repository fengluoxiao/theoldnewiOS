#!/usr/bin/env python3
"""Validate the archived, Windows-native J120 DART model fixture receipt.

This is a provenance checker for a generic Cortex-A57 QEMU peripheral fixture.
It never authorizes firmware, skips code-signing checks, or reports a guest boot.
"""
from __future__ import annotations
import hashlib, json, os, subprocess, sys
from pathlib import Path

PIN = '9b73f1542ce55f7e14e933efb3cdd7079621731d'
MARKER = 'J120 peripheral fixture: PASS (QOM/MMIO/UART/I2C/DART-mapper/AIC/AIC1/WDT/reset)'
EXPECTED_MACHINES = ['j120-peripheral-probe', 'none']
MAX_JSON = 128 * 1024
MAX_LOG = 2 * 1024 * 1024
MAX_BIN = 128 * 1024 * 1024
SOURCE_FILES = [
    'hw/arm/Kconfig',
    'hw/arm/apple-silicon/dart.c',
    'hw/arm/apple-silicon/j120-peripheral-probe.c',
    'include/hw/arm/apple-silicon/j120-peripheral-probe.h',
]

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def regular(root: Path, rel: str, limit: int) -> Path | None:
    p = root / rel
    try:
        rp = p.resolve(strict=True)
        rr = root.resolve(strict=True)
        if os.path.commonpath((str(rr), str(rp))) != str(rr):
            return None
        if p.is_symlink() or not rp.is_file() or rp.stat().st_size > limit:
            return None
        return rp
    except (OSError, ValueError):
        return None

def machine_names(text: str) -> list[str]:
    out, active = [], False
    for line in text.splitlines():
        line = line.strip()
        if line == 'Supported machines are:': active = True; continue
        if active and line: out.append(line.split(None, 1)[0])
    return out

def fail(checks: dict[str, bool], name: str, value: bool) -> None:
    checks[name] = bool(value)

def validate(receipt_path: Path) -> dict:
    root = receipt_path.resolve().parent
    receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
    checks: dict[str, bool] = {}
    fail(checks, 'receiptIdentity', receipt.get('artifact') == 'j120-dart-mapper-fixture-v1')
    fail(checks, 'scope', isinstance(receipt.get('scope'), str) and receipt['scope'].startswith('Windows-native pinned QEMU generic Cortex-A57 peripheral fixture only'))
    fail(checks, 'qemuSourcePinClaim', receipt.get('qemuCommit') == PIN)
    binary_claim = receipt.get('binary')
    binary = regular(root, 'qemu-system-aarch64.exe', MAX_BIN)
    fail(checks, 'binaryPresent', binary is not None)
    if binary and isinstance(binary_claim, dict):
        actual = sha256(binary)
        fail(checks, 'binarySha256', actual == str(binary_claim.get('sha256', '')).lower() and binary_claim.get('bytes') == binary.stat().st_size)
    else:
        actual = ''
        fail(checks, 'binarySha256', False)
    run = receipt.get('run', {})
    run_rel = run.get('directory') if isinstance(run, dict) else None
    run_root = None
    if isinstance(run_rel, str):
        candidate = root / run_rel
        try:
            rr = root.resolve(strict=True)
            rc = candidate.resolve(strict=True)
            if (os.path.commonpath((str(rr), str(rc))) == str(rr)
                    and candidate.is_dir() and not candidate.is_symlink()):
                run_root = rc
        except (OSError, ValueError):
            run_root = None
    fail(checks, 'runDirectory', run_root is not None)
    metadata = None
    if run_root:
        metadata_path = regular(root, str(Path(run_rel) / 'native-run-metadata.json'), MAX_JSON)
        if metadata_path:
            metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
    fail(checks, 'metadataPresent', isinstance(metadata, dict))
    if isinstance(metadata, dict):
        fail(checks, 'metadataBinarySha256', metadata.get('sha256') == actual)
        positive = metadata.get('positive')
        fail(checks, 'threePositiveRuns', isinstance(positive, list) and len(positive) == 3 and all(item.get('exitCode') == 0 and not item.get('timedOut') and item.get('markers') == 1 for item in positive))
        negative = metadata.get('negative')
        fail(checks, 'negativeMissingStop', isinstance(negative, dict) and negative.get('exitCode') == 1 and not negative.get('timedOut') and negative.get('markers') == 0)
        help_run = metadata.get('machineHelp')
        fail(checks, 'machineHelpExit', isinstance(help_run, dict) and help_run.get('exitCode') == 0)
    else:
        fail(checks, 'metadataBinarySha256', False); fail(checks, 'threePositiveRuns', False); fail(checks, 'negativeMissingStop', False); fail(checks, 'machineHelpExit', False)
    help_file = regular(root, str(Path(run_rel) / 'machine-help.stdout.txt'), MAX_LOG) if isinstance(run_rel, str) else None
    fail(checks, 'machineList', bool(help_file and machine_names(help_file.read_text(encoding='utf-8', errors='replace')) == EXPECTED_MACHINES))
    positive_log = regular(root, str(Path(run_rel) / 'fixture-1.stderr.txt'), MAX_LOG) if isinstance(run_rel, str) else None
    marker_count = 0
    warning_count = 0
    if positive_log:
        lines = positive_log.read_text(encoding='utf-8', errors='replace').splitlines()
        marker_count = sum(line.strip() == f'info: {MARKER}' for line in lines)
        warning_count = sum(line.lstrip().startswith('warning:') for line in lines)
    fail(checks, 'successMarker', marker_count == 1)
    fail(checks, 'sourceSnapshot', all(regular(root, str(Path('source-snapshot') / f), MAX_LOG) is not None for f in SOURCE_FILES))
    claim_sources = receipt.get('sourceSnapshot', [])
    source_hash_ok = isinstance(claim_sources, list) and len(claim_sources) == len(SOURCE_FILES)
    if source_hash_ok:
        for item in claim_sources:
            p = item.get('path') if isinstance(item, dict) else None
            file = regular(root, str(Path('source-snapshot') / p), MAX_LOG) if isinstance(p, str) else None
            source_hash_ok = source_hash_ok and file is not None and sha256(file) == str(item.get('sha256', '')).lower() and item.get('bytes') == file.stat().st_size
    fail(checks, 'sourceSnapshotHashes', source_hash_ok)
    geometry = regular(root, 'dart-dt-geometry.json', MAX_JSON)
    fail(checks, 'geometryPresent', geometry is not None)
    if geometry:
        g = json.loads(geometry.read_text(encoding='utf-8'))
        fail(checks, 'geometryIdentity', g.get('identity') == 'iPad7,1 / J120AP / 21H461' and g.get('nodeCount') == 249)
        n = g.get('nodes', {})
        fail(checks, 'geometryNodes', set(n) == {'dart-disp0', 'dart-ave', 'dart-apcie0'} and n.get('dart-apcie0', {}).get('dtInterrupts') == [271])
    else:
        fail(checks, 'geometryIdentity', False); fail(checks, 'geometryNodes', False)
    fail(checks, 'guestNegativeScope', receipt.get('guestBoundary', {}).get('springBoardVerified') is False and receipt.get('guestBoundary', {}).get('touchVerified') is False)
    return {'binding': 'bound' if all(checks.values()) else 'unverified', 'checks': checks, 'derived': {'binarySha256': actual, 'markerCount': marker_count, 'warningCount': warning_count, 'aicIrqCoverage': receipt.get('dartProfile', {}).get('actualAicIrqCoverage', [])}, 'receipt': receipt}

if __name__ == '__main__':
    if len(sys.argv) != 2: raise SystemExit('usage: validate-dart-fixture-receipt.py RECEIPT')
    result = validate(Path(sys.argv[1]))
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['binding'] == 'bound' else 1)


