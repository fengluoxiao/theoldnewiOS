"""Validate and stage an explicitly supplied iDroid GPU runtime for compact Linux."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import plistlib
import re
import shutil
import stat
import struct
from typing import Any


RUNTIME_DIR = PurePosixPath("/usr/local/libexec/idroid-vgpu")
LOADER = "ld-linux-aarch64.so.1"
LOADER_PATH = PurePosixPath("/lib") / LOADER
ICD_LIBRARY = "libvulkan_virtio.so"
ICD_API_VERSION = "1.3.0"
MAX_PAYLOAD_BYTES = 92 * (1 << 20)
MAX_FILES = 128
MAX_GUEST_IOS = (18, 7, 13)
PROGRAMS = frozenset({"gpu-host", "reims-vgpu-compile"})
REQUIRED_LIBRARIES = frozenset({"libc.so.6", "libreims_vgpu.so", "libvulkan.so.1", ICD_LIBRARY})
BUNDLE = "reims-graphics.bundle"
BUNDLE_EXE = "reims-graphics"
WIRE_MARKER = "wire-version-3"
SO_NAME = re.compile(r"[A-Za-z0-9_+.-]+\.so(?:\.[0-9]+)*\Z")


class PayloadError(ValueError):
    pass


def _check_path(path: Path, *, directory: bool) -> int:
    info = path.lstat()
    is_expected_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not is_expected_type or getattr(info, "st_file_attributes", 0) & 0x400:
        raise PayloadError(f"expected a real {'directory' if directory else 'file'}: {path}")
    return info.st_size


def _check_names(path: Path, required: set[str] | frozenset[str],
                 optional: frozenset[str] = frozenset()) -> None:
    _check_path(path, directory=True)
    names = {entry.name for entry in path.iterdir()}
    if not required <= names or names - required - optional:
        raise PayloadError(f"invalid contents of {path}: missing={sorted(required - names)}, "
                           f"unexpected={sorted(names - required - optional)}")


def _elf_dependencies(source: Path, *, program: bool) -> set[str]:
    data = source.read_bytes()
    name = source.name
    if len(data) < 64 or data[:7] != b"\x7fELF\x02\x01\x01" or data[7] not in (0, 3):
        raise PayloadError(f"expected Linux ELF64 little-endian: {name}")
    kind, machine, version = struct.unpack_from("<HHI", data, 16)
    entry, program_offset = struct.unpack_from("<QQ", data, 24)
    header_size, entry_size, count = struct.unpack_from("<HHH", data, 52)
    if machine != 183 or version != 1 or kind not in ((2, 3) if program else (3,)):
        raise PayloadError(f"wrong AArch64 ELF type or machine: {name}")
    if header_size != 64 or entry_size != 56 or not 1 <= count <= 128 or \
            program_offset < header_size or program_offset + count * entry_size > len(data):
        raise PayloadError(f"invalid ELF program header table: {name}")

    loads = []
    interpreter = None
    dynamic = None
    for index in range(count):
        segment, flags, offset, address, _, size, memory_size, _ = struct.unpack_from(
            "<IIQQQQQQ", data, program_offset + index * entry_size,
        )
        if segment not in (1, 2, 3):
            continue
        if offset > len(data) or size > len(data) - offset or size > memory_size:
            raise PayloadError(f"invalid ELF segment bounds: {name}")
        if segment == 1:
            loads.append((offset, address, size, flags))
        elif segment == 2:
            if dynamic is not None or not size or size % 16 or size > 1 << 20:
                raise PayloadError(f"invalid ELF dynamic section: {name}")
            dynamic = (offset, offset + size)
        else:
            if interpreter is not None or size > 256:
                raise PayloadError(f"invalid ELF interpreter: {name}")
            interpreter = data[offset:offset + size]
    loader_bytes = str(LOADER_PATH).encode("ascii") + b"\0"
    if (program and interpreter != loader_bytes) or \
            (not program and interpreter is not None and
             (name != "libc.so.6" or interpreter != loader_bytes)):
        raise PayloadError(f"expected GNU/Linux interpreter {LOADER_PATH}: {name}")
    if not loads or dynamic is None or (program and not any(
            address <= entry < address + size and flags & 1
            for _, address, size, flags in loads)):
        raise PayloadError(f"missing ELF loadable image, entry, or dynamic section: {name}")

    dynamic_tags: dict[int, list[int]] = {}
    for position in range(*dynamic, 16):
        tag, value = struct.unpack_from("<qQ", data, position)
        if tag == 0:
            break
        dynamic_tags.setdefault(tag, []).append(value)
    else:
        raise PayloadError(f"unterminated ELF dynamic section: {name}")
    addresses = dynamic_tags.get(5, [])
    lengths = dynamic_tags.get(10, [])
    if len(addresses) != 1 or len(lengths) != 1 or not lengths[0]:
        raise PayloadError(f"missing ELF dynamic string table: {name}")
    table_address, table_size = addresses[0], lengths[0]
    for offset, address, size, _ in loads:
        relative = table_address - address
        if 0 <= relative <= size and table_size <= size - relative:
            table_offset = offset + relative
            break
    else:
        raise PayloadError(f"invalid ELF dynamic string table: {name}")

    def strings(tag: int) -> list[str]:
        result = []
        for index in dynamic_tags.get(tag, []):
            if index >= table_size:
                raise PayloadError(f"invalid ELF dynamic string offset: {name}")
            start = table_offset + index
            end = data.find(b"\0", start, min(table_offset + table_size, start + 256))
            if end <= start:
                raise PayloadError(f"invalid ELF dynamic string: {name}")
            result.append(data[start:end].decode("ascii"))
        return result

    soname = strings(14)
    if soname and soname != [name]:
        raise PayloadError(f"ELF SONAME does not match staged filename: {name}")
    allowed_runpaths = {"$ORIGIN", "$ORIGIN/lib", "$ORIGIN/../lib"}
    for runpath in strings(15) + strings(29):
        if not set(runpath.split(":")) <= allowed_runpaths:
            raise PayloadError(f"ELF library search path escapes the staged runtime: {name}")
    needed = set(strings(1))
    if any(not SO_NAME.fullmatch(library) for library in needed):
        raise PayloadError(f"unsafe ELF dependency name: {name}")
    if program and "libc.so.6" not in needed:
        raise PayloadError(f"GNU libc dependency is missing: {name}")
    return needed


def _validate_bundle(metadata: Path, executable: Path, marker: Path) -> None:
    if metadata.stat().st_size > 1 << 20 or marker.stat().st_size > 64:
        raise PayloadError("oversized iDroid Metal bundle metadata or wire marker")
    plist = plistlib.loads(metadata.read_bytes())
    if not isinstance(plist, dict) or plist.get("CFBundleExecutable") != BUNDLE_EXE or \
            plist.get("CFBundlePackageType") != "BNDL" or \
            plist.get("NSPrincipalClass") != "RgfxMetalDevice" or \
            plist.get("CFBundleSupportedPlatforms", ["iPhoneOS"]) != ["iPhoneOS"]:
        raise PayloadError("invalid iDroid Metal bundle Info.plist")
    minimum_text = plist.get("LSMinimumSystemVersion")
    if not isinstance(minimum_text, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,2}", minimum_text):
        raise PayloadError("invalid iDroid Metal bundle minimum iOS version")
    minimum_parts = tuple(int(part) for part in minimum_text.split("."))
    minimum_version = minimum_parts + (0,) * (3 - len(minimum_parts))
    if minimum_version > MAX_GUEST_IOS:
        raise PayloadError("iDroid Metal bundle Info.plist requires an unsupported guest iOS version")
    data = executable.read_bytes()
    if len(data) < 32:
        raise PayloadError("truncated iDroid Metal Mach-O")
    magic, cpu, subtype, file_type, count, size = struct.unpack_from("<6I", data)
    if magic != 0xFEEDFACF or cpu != 0x0100000C or subtype & 0x00FFFFFF != 2 or file_type != 8:
        raise PayloadError("expected a thin ARM64e Mach-O bundle")
    limit = 32 + size
    if not 1 <= count <= 4096 or limit > len(data):
        raise PayloadError("invalid iDroid Metal Mach-O command table")
    offset = 32
    platform_versions = []
    for _ in range(count):
        if offset + 8 > limit:
            raise PayloadError("truncated iDroid Metal Mach-O command")
        command, command_size = struct.unpack_from("<II", data, offset)
        if command_size < 8 or command_size % 8 or offset + command_size > limit:
            raise PayloadError("invalid iDroid Metal Mach-O command size")
        if command == 0x32:
            if command_size < 24:
                raise PayloadError("truncated iDroid Metal LC_BUILD_VERSION")
            platform, minimum = struct.unpack_from("<II", data, offset + 8)
            platform_versions.append((platform, (minimum >> 16, minimum >> 8 & 255, minimum & 255)))
        offset += command_size
    if offset != limit or len(platform_versions) != 1 or platform_versions[0][0] != 2:
        raise PayloadError("iDroid Metal bundle is not for the iPhoneOS device platform")
    if not (0, 0, 0) < platform_versions[0][1] <= MAX_GUEST_IOS:
        raise PayloadError("iDroid Metal bundle requires an unsupported guest iOS version")


def _stage_vgpu_payload(runtime: Path, rootfs: Path) -> dict[str, Any]:
    _check_names(runtime, PROGRAMS | {LOADER, "lib", BUNDLE})
    _check_path(rootfs, directory=True)
    if runtime.resolve().is_relative_to(rootfs.resolve()) or \
            rootfs.resolve().is_relative_to(runtime.resolve()):
        raise PayloadError("iDroid GPU input and rootfs directories must not overlap")
    lib_dir = runtime / "lib"
    _check_path(lib_dir, directory=True)
    libraries = {entry.name: entry for entry in lib_dir.iterdir()}
    missing = REQUIRED_LIBRARIES - libraries.keys()
    if missing or len(libraries) > MAX_FILES or any(
            not SO_NAME.fullmatch(name) or name == LOADER for name in libraries):
        raise PayloadError(f"invalid iDroid GPU library layout; missing={sorted(missing)}")

    bundle_dir = runtime / BUNDLE
    _check_names(bundle_dir, {"Info.plist", BUNDLE_EXE, WIRE_MARKER}, frozenset({"_CodeSignature"}))
    staged: dict[PurePosixPath, tuple[Path, bool]] = {
        RUNTIME_DIR / name: (runtime / name, True) for name in PROGRAMS
    }
    staged[LOADER_PATH] = (runtime / LOADER, True)
    staged.update({RUNTIME_DIR / "lib" / name: (path, False) for name, path in libraries.items()})
    for name in ("Info.plist", BUNDLE_EXE, WIRE_MARKER):
        staged[RUNTIME_DIR / BUNDLE / name] = (bundle_dir / name, name == BUNDLE_EXE)
    signature = bundle_dir / "_CodeSignature"
    if signature.exists() or signature.is_symlink():
        _check_names(signature, {"CodeResources"})
        staged[RUNTIME_DIR / BUNDLE / "_CodeSignature/CodeResources"] = (
            signature / "CodeResources", False,
        )
    icd_path = RUNTIME_DIR / "virtio_icd.json"
    icd = (json.dumps({"file_format_version": "1.0.0", "ICD": {
        "library_path": str(RUNTIME_DIR / "lib" / ICD_LIBRARY),
        "api_version": ICD_API_VERSION,
    }}, sort_keys=True, indent=2) + "\n").encode("ascii")
    sizes = {path: _check_path(source, directory=False) for path, (source, _) in staged.items()}
    payload_bytes = sum(sizes.values()) + len(icd)
    if len(staged) + 1 > MAX_FILES or payload_bytes > MAX_PAYLOAD_BYTES:
        raise PayloadError(f"iDroid GPU payload exceeds the file budget or {MAX_PAYLOAD_BYTES} bytes")

    for name, path in {**libraries, **{name: runtime / name for name in PROGRAMS | {LOADER}}}.items():
        missing = _elf_dependencies(path, program=name in PROGRAMS) - libraries.keys() - {LOADER}
        if missing:
            raise PayloadError(f"unresolved ELF dependencies for {name}: {', '.join(sorted(missing))}")
    _validate_bundle(bundle_dir / "Info.plist", bundle_dir / BUNDLE_EXE, bundle_dir / WIRE_MARKER)

    paths = sorted([*staged, icd_path], key=str)
    destinations = {path: rootfs.joinpath(*path.parts[1:]) for path in paths}
    for destination in destinations.values():
        for parent in destination.parents:
            if parent == rootfs:
                break
            if parent.exists() or parent.is_symlink():
                _check_path(parent, directory=True)
        if destination.exists() or destination.is_symlink():
            raise PayloadError(f"refusing to overwrite rootfs path: {destination}")

    inventory = []
    for path in paths:
        destination = destinations[path]
        destination.parent.mkdir(parents=True, exist_ok=True)
        executable = False
        if path == icd_path:
            with destination.open("xb") as output:
                output.write(icd)
        else:
            source, executable = staged[path]
            with source.open("rb") as input_file, destination.open("xb") as output:
                shutil.copyfileobj(input_file, output)
        destination.chmod(0o755 if executable else 0o644)
        size = destination.stat().st_size
        if size != sizes.get(path, len(icd)):
            raise PayloadError(f"iDroid GPU input size changed during staging: {path}")
        with destination.open("rb") as contents:
            digest = hashlib.file_digest(contents, "sha256").hexdigest()
        inventory.append({"path": str(path), "size_bytes": size, "sha256": digest,
                          "executable": executable})
    return {"schema": 1, "wire_version": 3, "vulkan_api_version": ICD_API_VERSION,
            "total_bytes": payload_bytes, "files": inventory}


def stage_vgpu_payload(runtime: Path, rootfs: Path) -> dict[str, Any]:
    """Stage into a temporary package root and return its byte and hash inventory."""
    try:
        return _stage_vgpu_payload(Path(runtime), Path(rootfs))
    except PayloadError:
        raise
    except (OSError, ValueError, plistlib.InvalidFileException, struct.error) as error:
        raise PayloadError(f"invalid iDroid GPU payload: {error}") from error
