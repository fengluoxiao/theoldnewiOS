"""Combine pinned original-resource layers without duplicate ZIP entries."""
from pathlib import Path
import shutil, zipfile


def merge(base, overlay, destination):
    replacement = 'System/Library/dyld/OldNewiOSFrameworks.plist'
    with zipfile.ZipFile(base) as a, zipfile.ZipFile(overlay) as b:
        names_a, names_b = set(a.namelist()), set(b.namelist())
        assert len(names_a) == len(a.infolist()) and len(names_b) == len(b.infolist())
        assert names_a & names_b == {replacement}, 'Unexpected resource replacement'
        with zipfile.ZipFile(destination, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as out:
            for archive in (a, b):
                for name in sorted(archive.namelist()):
                    if archive is a and name in names_b:
                        continue
                    assert not name.startswith('/') and '..' not in Path(name).parts
                    info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    with archive.open(name) as src, out.open(info, 'w') as dst:
                        shutil.copyfileobj(src, dst, 4 * 1024 * 1024)
