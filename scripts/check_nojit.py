#!/usr/bin/env python3
"""Check the actual CPU/host sources and the requested signing capabilities."""
from pathlib import Path
import plistlib
import re

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_ENTITLEMENTS = {
    'get-task-allow': True,
    'com.apple.developer.kernel.increased-memory-limit': True,
    'com.apple.developer.kernel.extended-virtual-addressing': True,
}
for relative in ['runtime/src/cpu.rs', 'ios/Sources/main.m',
                 'ios/Sources/NativeHost.swift', 'ios/Sources/TouchHLEHost-Bridging-Header.h']:
    text = (ROOT / relative).read_text(encoding='utf-8')
    for token in ['touchHLE_DynarmicWrapper', 'touchhle_ios_jit_available',
                  'StikDebug', 'dynamic-codesigning', 'PROT_EXEC', 'MAP_JIT']:
        if token in text:
            raise SystemExit(f'{relative} still references {token}')
for source in (ROOT / 'runtime/src/cpu/interpreter').glob('*.rs'):
    if re.search(r'pc\s*==\s*0x002[eEdD]', source.read_text(encoding='utf-8')):
        raise SystemExit(f'Application-specific CPU shortcut in {source}')
with (ROOT / 'ios/Config/OldNewiOS.entitlements').open('rb') as f:
    declared = plistlib.load(f)
    if declared != EXPECTED_ENTITLEMENTS:
        raise SystemExit(
            'This build must request exactly get-task-allow, increased-memory-limit '
            'and extended-virtual-addressing; no other entitlements are allowed')
workflow = (ROOT / '.github/workflows/ios.yml').read_text(encoding='utf-8')
assert 'runs-on: xcode-27' in workflow
assert all(runner.strip() == 'xcode-27' for runner in re.findall(r'^\s*runs-on:\s*(.+)$', workflow, re.M)), 'Only xcode-27 runners are authorized'
assert not re.search(r'ubuntu|xvfb|apt-get|wsl', workflow, re.I), 'Out-of-scope platform in workflow'
print('Interpreter-only CPU, reviewed host entitlements only; xcode-27 and native iOS27 build paths.')
