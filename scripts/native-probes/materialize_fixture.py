"""Extract original IPA payloads for native CI; never modify a guest byte.

Some supplied archives lost only the central directory. Local entries are
CRC-checked; incomplete payloads are rejected. No repaired IPA is produced.
"""
from pathlib import Path
import hashlib, json, plistlib, zipfile
from archive_entries import local_entries

def fixture_record(root,name):
    records=[]
    for filename in ['fixtures-new.json','public-manifest.json']:
        path=root/filename
        if path.exists():
            records.extend(item for item in json.loads(path.read_text(encoding='utf-8')) if item['fixture']==name)
    if not records:raise RuntimeError('No SHA-pinned fixture metadata for '+name)
    if len({item['sha256'] for item in records})!=1:
        raise RuntimeError('Conflicting original fixture hashes for '+name)
    return records[0]

def install(root, name, destination):
    record=fixture_record(root,name)
    original=root/'fixtures-new'/name
    raw=original.read_bytes()
    assert hashlib.sha256(raw).hexdigest()==record['sha256'], 'Original fixture SHA256 mismatch: '+name
    if zipfile.is_zipfile(original):
        with zipfile.ZipFile(original) as archive:
            files={entry.filename:archive.read(entry) for entry in archive.infolist() if not entry.is_dir()}
    else:
        entries,error=local_entries(raw)
        assert error is None, f'Incomplete original payload: {error}'
        files={name:data for name,data,_,_ in entries if not name.endswith('/')}
    info_name=next(n for n in files if n.startswith('Payload/') and n.count('/')==2 and n.endswith('/Info.plist'))
    prefix=info_name.rsplit('/',1)[0]+'/'
    info=plistlib.loads(files[info_name])
    executable=prefix+info['CFBundleExecutable']
    # The report contains per-slice hashes; verify the whole executable against
    # its original local entry by reading it once and comparing after writing.
    app=destination/(Path(name).stem+'.app');app.mkdir()
    for entry,data in files.items():
        if not entry.startswith(prefix):continue
        relative=entry[len(prefix):]
        path=(app/relative).resolve()
        assert path.is_relative_to(app.resolve())
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(data)
        if entry==executable:path.chmod(0o755)
    installed=app/info['CFBundleExecutable']
    assert hashlib.sha256(installed.read_bytes()).digest()==hashlib.sha256(files[executable]).digest()
    print('Original fixture SHA256:',record['sha256'],'unchanged executable SHA256:',hashlib.sha256(files[executable]).hexdigest(),flush=True)
    return app.name
