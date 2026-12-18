"""Stage/build the in-process IPSW library. Never execute a guest or a desktop preparer."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT/'firmware/preparer/sources.json').read_text())
DEVICE_BOARDS = ('n72ap', 'n88ap', 'n90ap')


def build_catalog(upstream):
    """Select real phone recipes from the pinned catalog, not IPSW UI examples."""
    source = upstream/'Portable/firmware/firmware-catalog.json'
    value = json.loads(source.read_text(encoding='utf-8'))
    if value.get('format') != 1 or not isinstance(value.get('entries'), list):
        raise RuntimeError('Pinned preparation catalog schema changed')
    entries = [entry for entry in value['entries']
               if entry.get('board') in DEVICE_BOARDS
               and entry.get('status') != 'coming_soon'
               and entry.get('source', {}).get('kind') == 'ipsw'
               and entry.get('recipe', {}).get('name') in ('n72', 'n88', 'n90', 'k48')
               and not entry.get('recipe', {}).get('keybag_ramdisk_from')
               and (int(entry['version'].split('.')[0]) >= 3)
               and (entry['board'] != 'n72ap' or int(entry['version'].split('.')[0]) <= 4)
               and (entry['board'] != 'n88ap' or int(entry['version'].split('.')[0]) <= 6)
               and (entry['board'] != 'n90ap' or int(entry['version'].split('.')[0]) <= 7)]
    if not entries:
        raise RuntimeError('Pinned preparation catalog has no phone entries')
    ids = [entry['id'] for entry in entries]
    if len(ids) != len(set(ids)):
        raise RuntimeError('Pinned preparation catalog contains duplicate phone IDs')
    return {'format': 1, 'entries': entries}


def obtain(spec, downloads):
    downloads.mkdir(parents=True, exist_ok=True)
    archive = downloads/spec['archive']
    if not archive.exists():
        with urllib.request.urlopen(spec['url'], timeout=90) as response, archive.open('wb') as out:
            shutil.copyfileobj(response, out)
    with archive.open('rb') as stream:
        actual = hashlib.file_digest(stream, 'sha256').hexdigest()
    if actual != spec['sha256']:
        raise RuntimeError('Preparer source digest mismatch: '+archive.name)
    return archive


def change(path, old, new):
    text = path.read_text(encoding='utf-8')
    if text.count(old) != 1:
        raise RuntimeError('Pinned preparer patch no longer matches: '+old[:100])
    path.write_text(text.replace(old, new), encoding='utf-8')


def stage(work, downloads):
    archive = obtain(LOCK['source'], downloads)
    upstream = work/'source'
    if upstream.exists():
        shutil.rmtree(upstream)
    upstream.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as package:
        for member in package.getmembers():
            parts = Path(member.name).parts[1:]
            if not parts or '..' in parts or member.issym() or member.islnk():
                continue
            keep = parts[0] in ('Cargo.lock', 'COPYING', 'LICENSE', 'LICENSE.txt') or (
                len(parts) > 1 and parts[:2] in (('crates', 'lighttouch-firmware'), ('crates', 'lighttouch-catalog'), ('Portable', 'firmware')))
            if not keep or not member.isfile():
                continue
            target = upstream.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(package.extractfile(member).read())
    shutil.copytree(ROOT/'firmware/preparer/ffi', upstream/'ffi', dirs_exist_ok=True)
    (upstream/'Cargo.toml').write_text('''[workspace]
resolver = "3"
members = ["crates/lighttouch-firmware", "crates/lighttouch-catalog", "ffi"]
[workspace.package]
version = "0.0.16"
edition = "2024"
license = "GPL-2.0-or-later"
[profile.release]
lto = "thin"
codegen-units = 4
strip = "debuginfo"
''')
    src = upstream/'crates/lighttouch-firmware/src'
    (upstream/'PreparationCatalog.json').write_text(
        json.dumps(build_catalog(upstream), separators=(',', ':'), ensure_ascii=False)+'\n', encoding='utf-8')
    # Keep the iOS link small and limit it to legacy phone preparation. No
    # CLI, A6 restore, crash reporter, package catalog downloads or Cydia code.
    shutil.copy2(ROOT/'firmware/preparer/oneshot.rs', src/'oneshot.rs')
    # No subprocess, engine loading or CLI discovery in the iOS library.
    boot = src/'boot.rs'
    text = boot.read_text(encoding='utf-8')
    start = text.index('pub fn ipad(')
    end = text.index('\n}', start)
    region = text[start:end]
    if '"-no-reboot"' not in region:
        raise RuntimeError('Pinned iPad boot argv has no expected no-reboot argument')
    region = region.replace(', "-no-reboot"', '', 1)
    text = text[:start] + region + text[end:]
    start = text.index('pub fn accel(multi: bool) -> String {')
    end = text.index('\n}', start) + 2
    text = text[:start] + '''pub fn accel(_multi: bool) -> String {
    "tcg,thread=single,tb-size=64".to_string()
}''' + text[end:]
    boot.write_text(text, encoding='utf-8')
    # Preparation one-shots need guest shutdown to return control to this
    # process before the next recipe phase changes the existing VM state.
    # K48's recipe already inherits the updated one-shot argv adapter.
    # Retain raw sparse page files consumed by our pinned engine, not QCOW2.
    change(src/'create.rs', 'crate::nand_disk::pack(&c.nand, &|n| done.add(n))?;',
           '// OldNewFirmware retains the raw sparse NAND page files.')
    change(src/'create.rs', 'let data = crate::nand_disk::data_bytes(&c.nand)?;\n        let done = ByteCount::new(2 * data);',
           'let files = files::tree_files(&c.nand)?;\n        let data = files.iter().try_fold(0u64, |sum, f| std::fs::metadata(c.nand.join(f)).map(|m| sum + m.len()))?;\n        let done = ByteCount::new(data);')
    # All file I/O loops share this cancellation boundary. No unwinding or
    # exception across C callbacks; interrupted work remains unpublished.
    change(src/'posio.rs', 'pub fn read_at(f: &File, buf: &mut [u8], offset: u64) -> io::Result<usize> {',
           'pub fn read_at(f: &File, buf: &mut [u8], offset: u64) -> io::Result<usize> {\n    crate::oneshot::check_cancel()?;')
    change(src/'posio.rs', 'pub fn write_at(f: &File, buf: &[u8], offset: u64) -> io::Result<usize> {',
           'pub fn write_at(f: &File, buf: &[u8], offset: u64) -> io::Result<usize> {\n    crate::oneshot::check_cancel()?;')
    change(src/'files.rs', '        let n = file.read(&mut buffer)?;',
           '        crate::oneshot::check_cancel()?;\n        let n = file.read(&mut buffer)?;')
    change(src/'create.rs', '            progress.next(index, &steps[index - 1]);',
           '            progress.next(index, &steps[index - 1]);')
    # Upstream timeouts were measured with JIT. A larger bounded foreground
    # budget is not a speed claim; the app reports measured step progress.
    change(src/'k48_recipe.rs', 'oneshot_timeout: 900.0,', 'oneshot_timeout: 7200.0,')
    # Preserve the upstream private NOR overlay. The QEMU NOR device verifies
    # that nor-rw is a distinct file from nor; merge only after guest halt.
    kb = src/'n72keybag.rs'
    change(kb, 'let serial = work.join("keybag.log");\n    std::fs::copy(out.join("nor.bin"), &nor)?;',
           'let serial = work.join("keybag.log");\n    let before = read(&out.join("nor.bin"))?;\n    std::fs::copy(out.join("nor.bin"), &nor)?;')
    change(kb, 'if written == read(&stock)? {', 'if written == before {')
    change(kb, 'if written == before {\n        return Err(failed("keybag boot: NOR unchanged, effaceable was not written"));\n    }\n    std::fs::write(&stock, written)?;',
           'if written == before {\n        return Err(failed("keybag boot: NOR unchanged, effaceable was not written"));\n    }\n    if read(&nor)? != written {\n        return Err(failed("keybag boot: private NOR copy changed before merge"));\n    }\n    std::fs::write(&stock, written)?;')
    # Guard against regressing to nor-rw aliasing the base image. QEMU checks
    # file identity and requires an existing, exactly 1 MiB private copy.
    nor_source = kb.read_text(encoding='utf-8')
    required_nor_contract = (
        'let nor = work.join("nor.rw");',
        'let before = read(&out.join("nor.bin"))?;',
        'std::fs::copy(out.join("nor.bin"), &nor)?;',
        'if written == before {',
        'if read(&nor)? != written {',
        'std::fs::write(&stock, written)?;',
    )
    missing_nor_contract = [snippet for snippet in required_nor_contract if snippet not in nor_source]
    if missing_nor_contract:
        raise RuntimeError('n72 keybag boot must preserve a distinct nor-rw copy: '+repr(missing_nor_contract))
    change(kb, 'None, 300.0, log, Some(during)', 'None, 7200.0, log, Some(during)')
    # iOS's container TMPDIR itself can exceed AF_UNIX sun_path limits. Never
    # append a work directory or PID: use one fixed short name under TMPDIR.
    change(kb, 'let mut path = work.join("gdb.sock");\n        if path.as_os_str().len() >= 100 {\n            let dir = std::env::temp_dir().join(format!("lt-gdb-{}", std::process::id()));\n            std::fs::create_dir_all(&dir)?;\n            use std::os::unix::fs::PermissionsExt;\n            std::fs::set_permissions(&dir, std::fs::Permissions::from_mode(0o700))?;\n            path = dir.join("gdb.sock");\n        }\n        let _ = std::fs::remove_file(&path);\n        Ok(Stub::Unix(path))',
           'let directory = std::env::temp_dir();\n        let path = directory.join("g.sock");\n        let path_length = path.to_string_lossy().as_bytes().len();\n        if path_length >= 104 {\n            return Err(failed(format!("temporary directory is too long for an iOS GDB Unix socket ({} bytes)", path_length)));\n        }\n        let _ = std::fs::remove_file(&path);\n        Ok(Stub::Unix(path))')
    # Reuse the synthetic Wi-Fi/BT/ECID identity recorded for normal boot.
    # Otherwise the restore-ramdisk phase looks like a second different board.
    recipe = src/'n72_recipe.rs'
    change(recipe,
           'let machine: BTreeMap<String, String> = MACHINE.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect();',
           '''let mut machine: BTreeMap<String, String> = MACHINE.iter().map(|(k, v)| (k.to_string(), v.to_string())).collect();
        if let Some(ident) = &self.ident {
            if let Some(value) = ident.get("wifi-mac") { machine.insert("wifi-mac".into(), value.into()); }
            if let Some(value) = ident.get("bt-mac") { machine.insert("bt-mac".into(), value.into()); }
            if let Some(value) = ident.get("unique-chip-id") { machine.insert("ecid".into(), value.into()); }
        }''')
    keybag_source = kb.read_text(encoding='utf-8')
    if 'let path = directory.join("g.sock");' not in keybag_source or 'work.join("gdb.sock")' in keybag_source or 'path_length >= 104' not in keybag_source:
        raise RuntimeError('n72 keybag GDB socket must use the bounded short TMPDIR path')
    # Use our reviewed pruned lock after the first dependency resolution.
    if (ROOT/'firmware/preparer/Cargo.lock').is_file():
        shutil.copy2(ROOT/'firmware/preparer/Cargo.lock', upstream/'Cargo.lock')
    return upstream


def stage_catalog(upstream, output):
    catalog = build_catalog(upstream)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(catalog, separators=(',', ':'), ensure_ascii=False)+'\n', encoding='utf-8')
    return catalog


def guest_input_path(engine, name):
    if not isinstance(name, str) or '\\' in name or ':' in name or not name.startswith(('contrib/', 'include/', 'tests/')):
        raise RuntimeError('Invalid guest helper input path')
    path = (engine/name).resolve()
    if not path.is_relative_to(engine.resolve()) or '..' in Path(name).parts:
        raise RuntimeError('Guest helper input escapes engine checkout')
    return path


def ensure_guest_inputs(engine, manifest, engine_spec):
    inputs = manifest.get('inputs')
    if not isinstance(inputs, dict) or not inputs:
        raise RuntimeError('Guest helper manifest has no source inputs')
    for name, digest in inputs.items():
        path = guest_input_path(engine, name)
        if not path.is_file():
            repository = engine_spec['repository'].removesuffix('.git')
            url = repository+'/raw/'+engine_spec['commit']+'/'+name
            with urllib.request.urlopen(url, timeout=60) as response:
                data = response.read()
            if hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest() != digest:
                raise RuntimeError('Guest helper/engine input differs: '+name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest() != digest:
            raise RuntimeError('Guest helper/engine input differs: '+name)


def guest_tools(work, downloads, engine):
    archive = obtain(LOCK['guest_tools'], downloads)
    target = work/'guest-tools'
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as package:
        prefix = LOCK['guest_tools']['directory']
        manifest = json.loads(package.read(prefix+'manifest.json'))
        if manifest['source']['commit'] != LOCK['guest_tools']['engine_commit']:
            raise RuntimeError('Unexpected guest helper source')
        # Source commits differ: compare actual build inputs instead of
        # assuming protocol compatibility. Normalize checkout line endings.
        checked = 0
        for name, digest in manifest['inputs'].items():
            path = guest_input_path(engine, name)
            if not path.is_file():
                raise RuntimeError('Missing guest helper/engine input: '+name)
            if hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest() != digest:
                raise RuntimeError('Guest helper/engine input differs: '+name)
            checked += 1
        files = {}
        for item in package.infolist():
            if not item.filename.startswith(prefix) or item.is_dir():
                continue
            name = item.filename[len(prefix):]
            if '/' in name or '\\' in name or name in ('.', '..'):
                raise RuntimeError('Nested guest helper path')
            data = package.read(item)
            (target/name).write_bytes(data)
            files[name] = hashlib.sha256(data).hexdigest()
    return target, {'source': LOCK, 'files': files, 'matched_build_inputs': checked, 'guest_executed': False}


def build(work, downloads, env):
    upstream = stage(work, downloads)
    subprocess.run(['rustup', 'target', 'add', 'aarch64-apple-ios'], check=True, env=env)
    subprocess.run(['cargo', 'build', '--release', '--lib', '-p', 'oldnew-preparer',
                    '--target', 'aarch64-apple-ios'], cwd=upstream, check=True, env=env)
    return upstream/'target/aarch64-apple-ios/release/liboldnew_preparer.a'


def bundle(work, downloads, engine):
    upstream=stage(work,downloads)
    guest_dir, receipt=guest_tools(work,downloads,engine)
    catalog=build_catalog(upstream)
    return {'source_dir':upstream,'guest_tools_dir':guest_dir,'guest_tools':receipt,
            'catalog':catalog,'catalog_path':upstream/'PreparationCatalog.json'}
