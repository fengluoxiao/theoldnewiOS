#!/usr/bin/env python3
"""Validate IPA structure, arm64 device code, SDK and interpreter build receipt."""
from pathlib import Path
import json
import plistlib
import struct
import sys
import zipfile

ipa = Path(sys.argv[1])
base = 'Payload/OldNewiOS.app/'
with zipfile.ZipFile(ipa) as archive:
    assert archive.testzip() is None, 'Damaged ZIP entry'
    info = plistlib.loads(archive.read(base + 'Info.plist'))
    assert info['CFBundleIdentifier'] == 'io.github.fengluoxiao.theoldnewios'
    assert info['CFBundleExecutable'] == 'OldNewiOS'
    assert info.get('DTSDKName', '').startswith('iphoneos27.'), info.get('DTSDKName')
    executable = archive.read(base + 'OldNewiOS')
    magic, cpu_type = struct.unpack_from('<II', executable)
    assert magic == 0xfeedfacf and cpu_type == 0x100000c, 'Expected arm64 Mach-O'
    for library in ['liboldnewios_core.dylib', 'libSDL2-2.0.0.dylib']:
        assert base + 'Frameworks/' + library in archive.namelist(), library
    receipt = json.loads(archive.read(base + 'oldnewios-build.json'))
    assert receipt['cpu_backend'] == 'interpreter'
    assert receipt['guest_jit'] is False and receipt['guest_aot'] is False
    assert receipt['xcode'].startswith('Xcode 27.')
    forbidden = ['.mobileprovision', '.mobiledevicepairing', '.p12', '.ipa']
    for name in archive.namelist():
        assert not any(name.endswith(suffix) for suffix in forbidden), name
    print(f'Validated: {ipa.name}; arm64; {receipt["xcode"]}; {info["DTSDKName"]}; interpreter only.')
