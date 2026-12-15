#!/usr/bin/env python3
"""Add complete original framework resources and provider requirements to a pack.

This packages original files; it does not establish that their runtime imports
or system-service dependencies are supported. The resulting payload is private.
"""
from pathlib import Path, PurePosixPath
import argparse
import hashlib
import json
import plistlib
import shutil
import zipfile
from scan_cached_framework_contracts import Cache

MANIFEST = 'System/Library/dyld/OldNewiOSFrameworks.plist'
CACHE = 'System/Library/dyld/dyld_shared_cache_armv7'


def checked_name(name):
    path = PurePosixPath(name)
    if path.is_absolute() or '..' in path.parts or '\\' in name:
        raise ValueError('Invalid pack path: ' + name)
    return path.as_posix()


def build(base, resources, cache_path, frameworks, output):
    base, resources, cache_path, output = map(Path, (base, resources, cache_path, output))
    if output.exists():
        raise ValueError('Refusing to overwrite an existing resource pack')
    cache = Cache(cache_path)
    frameworks = list(dict.fromkeys(frameworks))
    for framework in frameworks:
        if framework not in cache.images:
            raise ValueError('Framework is absent from the reference cache: ' + framework)
        bundle = resources / framework.lstrip('/')
        info = bundle.parent / 'Info.plist'
        if not info.is_file():
            raise ValueError('Framework resources are absent: ' + str(info))
        if plistlib.loads(info.read_bytes()).get('CFBundleExecutable') != bundle.name:
            raise ValueError('Framework executable does not match its resources: ' + framework)
    entries = {}
    for path in sorted(resources.rglob('*')):
        if path.is_symlink():
            raise ValueError('Resolve resource symlinks before packaging: ' + str(path))
        if path.is_file():
            entries[checked_name(path.relative_to(resources).as_posix())] = path
    cache_digest = hashlib.sha256(cache.data).hexdigest()
    output.parent.mkdir(parents=True, exist_ok=True)
    receipt = {'evidence': 'original files and metadata verified; no application behavior test',
               'cache_sha256': cache_digest, 'original_frameworks': frameworks,
               'added_resources': [], 'base_pack': base.name}
    with zipfile.ZipFile(base) as source:
        if len(set(source.namelist())) != len(source.namelist()):
            raise ValueError('Base pack contains duplicate paths')
        metadata = plistlib.loads(source.read(MANIFEST))
        metadata['Images'] = list(dict.fromkeys([*metadata['Images'], *frameworks]))
        metadata['RequiredOriginalImages'] = list(dict.fromkeys([
            *metadata.get('RequiredOriginalImages', []), *frameworks]))
        metadata['CacheSHA256'] = cache_digest
        with source.open(CACHE) as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if digest != cache_digest:
            raise ValueError('Base pack and framework resources use different caches')
        with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as target:
            for item in source.infolist():
                name = checked_name(item.filename)
                if name == MANIFEST or name in entries:
                    continue
                with source.open(item) as incoming, target.open(name, 'w', force_zip64=True) as outgoing:
                    shutil.copyfileobj(incoming, outgoing, 1024 * 1024)
            for name, path in entries.items():
                target.write(path, name)
                receipt['added_resources'].append({
                    'path': name, 'size': path.stat().st_size,
                    'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
            target.writestr(MANIFEST, plistlib.dumps(metadata))
    with zipfile.ZipFile(output) as result:
        if result.testzip() is not None:
            raise ValueError('Pack failed CRC verification')
        assert len(set(result.namelist())) == len(result.namelist())
    with output.open('rb') as stream:
        receipt['sha256'] = hashlib.file_digest(stream, 'sha256').hexdigest()
    receipt['pack'] = output.name
    receipt['size'] = output.stat().st_size
    output.with_suffix('.receipt.json').write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', required=True, type=Path)
    parser.add_argument('--resources', required=True, type=Path)
    parser.add_argument('--cache', required=True, type=Path)
    parser.add_argument('--framework', action='append', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    receipt = build(args.base, args.resources, args.cache, args.framework, args.output)
    print(json.dumps({key: value for key, value in receipt.items()
                      if key != 'added_resources'}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
