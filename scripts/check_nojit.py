#!/usr/bin/env python3
"""Check the actual CPU/host sources and the requested signing capabilities."""
from pathlib import Path
import plistlib
import re

ROOT = Path(__file__).resolve().parents[1]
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
    if plistlib.load(f):
        raise SystemExit('This build requests no special entitlements')
workflow = (ROOT / '.github/workflows/ios.yml').read_text(encoding='utf-8')
assert 'runs-on: xcode-27' in workflow
print('Interpreter-only CPU, no debugger/JIT launch gate, no special entitlements; xcode-27 selected.')
