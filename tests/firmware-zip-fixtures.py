"""Synthetic ZIP resources only. Never download or boot a guest firmware."""
import io
from pathlib import Path
import plistlib
import stat
import sys
import zipfile

root = Path(sys.argv[1])
root.mkdir(parents=True, exist_ok=True)
manifest = plistlib.dumps({'ProductVersion': '4.2.1', 'ProductBuildVersion': '8C148',
                           'SupportedProductTypes': ['iPod2,1'], 'DeviceMap': [{'SCEP': 2}]})
build_manifest = plistlib.dumps({'ProductVersion': '4.2.1', 'ProductBuildVersion': '8C148',
                                 'SupportedProductTypes': ['iPod2,1'],
                                 'BuildIdentities': [{'Info': {'DeviceClass': 'n72ap', 'BoardConfig': 'n72ap'}}]})


def package(name, entries, mode=zipfile.ZIP_DEFLATED):
    with zipfile.ZipFile(root / (name + '.zip'), 'w', compression=mode) as z:
        z.writestr('Restore.plist', manifest)
        z.writestr('BuildManifest.plist', build_manifest)
        for path, data in entries:
            z.writestr(path, data)


package('valid-store', [('Firmware/test.bin', b'a' * 65537)], zipfile.ZIP_STORED)
package('valid-deflate', [('Firmware/test.bin', b'abcdef' * 500000)])
with zipfile.ZipFile(root / 'valid-zip64.zip', 'w') as z:
    z.writestr('Restore.plist', manifest)
    z.writestr('BuildManifest.plist', build_manifest)
    with z.open('Firmware/test.bin', 'w', force_zip64=True) as f:
        f.write(b'zip64\n' * 1000)
for index, path in enumerate(['../escape', '/absolute', 'x/../../escape', 'x\\escape', 'C:/escape', 'x//y', 'x/./y']):
    package('bad-path-' + str(index), [(path, b'bad')])
link = zipfile.ZipInfo('symlink')
link.create_system = 3
link.external_attr = (stat.S_IFLNK | 0o777) << 16
package('bad-symlink', [(link, b'outside')])
package('bad-alias', [('Firmware/A', b'a'), ('Firmware/a', b'b')])
package('bad-prefix', [('Firmware/a', b'a'), ('Firmware/a/b', b'b')])
with zipfile.ZipFile(root / 'bad-not-ipsw.zip', 'w') as z:
    z.writestr('file', b'no restore manifest')
package('bad-crc', [('payload.bin', b'UNIQUE-PAYLOAD')], zipfile.ZIP_STORED)
p = root / 'bad-crc.zip'
data = p.read_bytes().replace(b'UNIQUE-PAYLOAD', b'CORRUPT-DATA!!', 1)
p.write_bytes(data)
