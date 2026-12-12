"""Combine pinned original-resource layers without duplicate ZIP entries."""
from pathlib import Path
import hashlib, shutil, struct, zipfile


def tree_digest(path):
    """Attest file bytes/paths independently of ZIP platform metadata/zlib."""
    result = hashlib.sha256()
    with zipfile.ZipFile(path) as archive:
        names = sorted(archive.namelist())
        assert len(names) == len(set(names))
        for name in names:
            data_hash = hashlib.sha256()
            size = 0
            with archive.open(name) as source:
                while chunk := source.read(4 * 1024 * 1024):
                    data_hash.update(chunk)
                    size += len(chunk)
            encoded = name.encode('utf-8')
            result.update(struct.pack('<IQ', len(encoded), size))
            result.update(encoded)
            result.update(data_hash.digest())
    return result.hexdigest()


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
