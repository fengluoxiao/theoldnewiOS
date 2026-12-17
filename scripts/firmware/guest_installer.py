"""Build our small ARMv6 guest helper with the pinned upstream legacy linker.

No imported SDK/firmware is distributed. The self-authored libSystem link stub
lists only public functions used here. The resulting helper runs through TCI.
"""
from pathlib import Path
import subprocess


def build(root, source, work, run, env):
    out = Path(work)/'guest-installer'
    out.mkdir(exist_ok=True)
    tool = out/'machotool'
    run(['xcrun', '--sdk', 'macosx', 'clang', '-O2', source/'contrib/armv6-toolchain/machotool.c', '-o', tool], env=env)
    stub = out/'libSystem.tbd'
    stub.write_text('''--- !tapi-tbd-v3
archs: [ armv7 ]
platform: ios
install-name: /usr/lib/libSystem.B.dylib
current-version: 125.2.1
compatibility-version: 1.0.0
exports:
  - archs: [ armv7 ]
    symbols: [ _dlopen, _dlsym, _write, __exit ]
...
''')
    obj=out/'install.o'
    run(['xcrun', 'clang', '-target', 'armv6-apple-ios5.0', '-marm', '-O2', '-fno-stack-protector',
         '-fno-builtin', '-nostdinc', '-c', root/'firmware/guest/install.c', '-o', obj], env=env)
    run([tool,'subtype',obj,'9'], env=env)
    helper=out/'install-guest'
    run(['xcrun','ld','-arch','armv7','-execute','-platform_version','ios','9.0','9.0',
         '-no_function_starts','-no_data_in_code_info','-no_uuid','-e','__start',
         '-L'+str(out),'-lSystem',obj,'-o',helper],env=env)
    run([tool,'mkold',helper,'--subtype','6'],env=env)
    run(['codesign','--force','--sign','-','--digest-algorithm=sha1',helper],env=env)
    import struct
    data=helper.read_bytes()
    magic,cpu,subtype,kind=struct.unpack_from('<4I',data)
    if (magic,cpu,subtype,kind)!=(0xfeedface,12,6,2):
        raise RuntimeError('Guest installer must remain ARMv6 Mach-O executable data')
    position=28;commands=[]
    for _ in range(struct.unpack_from('<I',data,16)[0]):
        command,size=struct.unpack_from('<II',data,position);commands.append(command);position+=size
    if 5 not in commands or 0x80000028 in commands:
        raise RuntimeError('Guest installer requires legacy LC_UNIXTHREAD entry')
    return helper
