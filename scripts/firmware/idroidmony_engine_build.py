#!/usr/bin/env python3
"""Build iDroidmony's pinned iOS arm64 JIT engine framework on macOS.

The build is intentionally isolated from guest execution: it compiles
``ios/engine/engine.sh`` from the pinned iDroidmony source checkout, validates
the resulting ``machine.framework`` ABI, and writes a deterministic receipt.
It does not run the VM or claim that iDroid/iOS 18 booted.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import plistlib
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from typing import Any, Iterable, Iterator


ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))
_ENGINE_LOCK = LOCK["ios_userspace"]["idroidmony"]["engine"]
SOURCE_REPOSITORY = "https://github.com/ZONGRUICHD-Rd/iDroidmony.git"
SOURCE_COMMIT = "62febf8785e284c35c9a34c37574fe19164ed7cd"
ENGINE_TREE_GIT_SHA1 = "8696256a6d764024f93af6ef9f8ec7d9cf37f331"
LOCAL_PATCH = ROOT / str(_ENGINE_LOCK["local_patch"])
LOCAL_PATCH_SHA256 = str(_ENGINE_LOCK["local_patch_sha256"])
LOCAL_PATCH_CHANGED_FILES = frozenset(_ENGINE_LOCK["local_patch_changed_files"])

WINDOWSIOS_REPOSITORY = "https://github.com/ammaarreshi/WindowsiOS.git"
WINDOWSIOS_COMMIT = "0071d6975287fd720b9046dfd3bd80b6f2aa765e"
VIRGLRENDERER_REPOSITORY = "https://github.com/utmapp/virglrenderer.git"
VIRGLRENDERER_COMMIT = "dd0652b13e589c4c124ea79123a3adcd85173f4f"

ENGINE_SCRIPT_RELATIVE = Path("ios/engine/engine.sh")
ENGINE_PATCH_RELATIVE = Path("ios/engine/engine.patch")
BOARD_HEADER_RELATIVE = Path("ios/engine/board.h")
VENUS_PATCH_RELATIVE = Path("ios/engine/venus.patch")
VENUS_CONFIG_RELATIVE = Path("ios/engine/venus_config.h")
ENGINE_FILE_SHA256 = {
    ENGINE_SCRIPT_RELATIVE.as_posix():
        "27bd1639ee3bd1837958e237f77853daf3b775106fa327faf4f4d72c109387eb",
    ENGINE_PATCH_RELATIVE.as_posix():
        "c32c0b7f5ce3b71d1879aa645f246286d0ea7da853c4eb934ee50792cba32a86",
    BOARD_HEADER_RELATIVE.as_posix():
        "590fbf013492f61f1454b7af1bbf31a0e1c1e30dd75e186ac363066225a57ee0",
    VENUS_PATCH_RELATIVE.as_posix():
        "91401d8219743e30d22a05925f535c3571fe15f9dd0e6864a7b727b35187141c",
    VENUS_CONFIG_RELATIVE.as_posix():
        "b19994326dd3aad3b9a2544297538fcbdef24fdf3501a378ff302d2ae8d5f864",
}

FRAMEWORK_NAME = "machine.framework"
EXECUTABLE_NAME = "machine"
BUNDLE_IDENTIFIER = "moe.n4tsu.droidmony.machine"
INSTALL_NAME = "@rpath/machine.framework/machine"
MINIMUM_IOS_MAJOR = 16
SDK_MAJOR = 27
REQUIRED_EXPORTS = (
    "_dm_create",
    "_dm_run",
    "_dm_stop",
    "_dm_hold",
    "_dm_heat",
    "_dm_shown",
    "_dm_shared",
    "_dm_jit",
    "_dm_apart",
)
EXPECTED_FRAMEWORK_FILES = frozenset({EXECUTABLE_NAME, "Info.plist"})

CPU_TYPE_ARM64 = 0x0100000C
CPU_SUBTYPE_MASK = 0x00FFFFFF
MH_DYLIB = 6
LC_SYMTAB = 0x02
LC_ID_DYLIB = 0x0D
LC_CODE_SIGNATURE = 0x1D
LC_BUILD_VERSION = 0x32
PLATFORM_IOS = 2


class BuildError(RuntimeError):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    with path.open("rb") as contents:
        return hashlib.file_digest(contents, "sha256").hexdigest()


def sha256_lf(path: Path) -> str:
    data = path.read_bytes()
    if b"\0" in data:
        raise BuildError(f"pinned text source contains NUL bytes: {path}")
    return sha256_bytes(data.replace(b"\r\n", b"\n"))


def run_command(
    argv: Iterable[str | Path],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    capture: bool = True,
) -> bytes:
    rendered = [str(part) for part in argv]
    try:
        result = subprocess.run(
            rendered,
            cwd=str(cwd) if cwd is not None else None,
            env=env,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
            check=False,
        )
    except OSError as error:
        raise BuildError(f"could not run {rendered[0]}: {error}") from error
    if result.returncode:
        detail = ""
        if capture:
            detail = (result.stderr or result.stdout or b"").decode(
                "utf-8", errors="replace"
            ).strip()
        suffix = f": {detail}" if detail else ""
        raise BuildError(
            f"{' '.join(rendered[:4])} failed ({result.returncode}){suffix}"
        )
    return result.stdout or b""


def git_output(source: Path, *arguments: str) -> str:
    return run_command(["git", "-C", source, *arguments]).decode("utf-8").strip()


def ensure_macos_arm64(
    platform_name: str | None = None, machine: str | None = None
) -> str:
    actual_platform = platform.system() if platform_name is None else platform_name
    actual_machine = platform.machine() if machine is None else machine
    if actual_platform != "Darwin":
        raise BuildError("the iDroidmony engine framework must be built on macOS")
    if actual_machine not in ("arm64", "arm64e"):
        raise BuildError(
            f"the iDroidmony engine framework requires an arm64 Mac; got {actual_machine}"
        )
    return "macOS-arm64"


def validate_xcode27() -> dict[str, str]:
    xcode_output = run_command(["xcodebuild", "-version"]).decode(
        "utf-8", errors="replace"
    )
    match = re.search(r"(?m)^Xcode\s+(\d+(?:\.\d+)*)\s*$", xcode_output)
    if match is None:
        raise BuildError("could not determine the installed Xcode version")
    xcode_version = match.group(1)
    if int(xcode_version.split(".", 1)[0]) != SDK_MAJOR:
        raise BuildError(f"Xcode {SDK_MAJOR} is required; found Xcode {xcode_version}")
    sdk_output = run_command(
        ["xcrun", "--sdk", "iphoneos", "--show-sdk-version"]
    ).decode("utf-8", errors="replace").strip()
    if not re.fullmatch(r"\d+(?:\.\d+)*", sdk_output):
        raise BuildError(f"invalid iPhoneOS SDK version: {sdk_output!r}")
    if int(sdk_output.split(".", 1)[0]) != SDK_MAJOR:
        raise BuildError(
            f"the iPhoneOS {SDK_MAJOR} SDK is required; found {sdk_output}"
        )
    return {"xcode": xcode_version, "iphoneos_sdk": sdk_output}


def verify_source(source: Path, *, expected_commit: str = SOURCE_COMMIT) -> dict[str, Any]:
    try:
        source = Path(source).resolve(strict=True)
    except OSError as error:
        raise BuildError(f"iDroidmony source is unavailable: {error}") from error
    if not source.is_dir():
        raise BuildError(f"iDroidmony source is not a directory: {source}")
    actual_commit = git_output(source, "rev-parse", "HEAD")
    if actual_commit != expected_commit:
        raise BuildError(
            f"iDroidmony source must be at {expected_commit}; got {actual_commit}"
        )
    tree = git_output(source, "rev-parse", f"{expected_commit}:ios/engine")
    if tree != ENGINE_TREE_GIT_SHA1:
        raise BuildError(
            f"iDroidmony ios/engine tree changed: expected "
            f"{ENGINE_TREE_GIT_SHA1}, got {tree}"
        )
    dirty = git_output(
        source,
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--",
        "ios/engine",
    )
    if dirty:
        raise BuildError("iDroidmony ios/engine has tracked or untracked changes")
    records: dict[str, str] = {}
    for relative, expected_hash in ENGINE_FILE_SHA256.items():
        path = source / relative
        try:
            metadata = path.lstat()
        except OSError as error:
            raise BuildError(f"missing pinned iDroidmony engine file: {relative}") from error
        if not stat.S_ISREG(metadata.st_mode):
            raise BuildError(f"pinned iDroidmony engine file is not regular: {relative}")
        actual_hash = sha256_lf(path)
        if actual_hash != expected_hash:
            raise BuildError(f"pinned iDroidmony engine file hash mismatch: {relative}")
        records[relative] = actual_hash
    script = (source / ENGINE_SCRIPT_RELATIVE).read_bytes()
    if WINDOWSIOS_COMMIT.encode("ascii") not in script:
        raise BuildError("engine.sh does not pin the expected WindowsiOS commit")
    if VIRGLRENDERER_COMMIT.encode("ascii") not in script:
        raise BuildError("engine.sh does not pin the expected virglrenderer commit")
    return {
        "commit": actual_commit,
        "engine_tree_git_sha1": tree,
        "files": records,
        "windowsios_commit": WINDOWSIOS_COMMIT,
        "virglrenderer_commit": VIRGLRENDERER_COMMIT,
    }


def verify_local_patch() -> str:
    if not LOCAL_PATCH.is_file():
        raise BuildError(f"missing reviewed iDroidmony low-JIT patch: {LOCAL_PATCH}")
    data = LOCAL_PATCH.read_bytes()
    digest = sha256_bytes(data)
    if digest != LOCAL_PATCH_SHA256:
        raise BuildError(
            "iDroidmony low-JIT patch checksum mismatch: "
            f"expected {LOCAL_PATCH_SHA256}, got {digest}"
        )
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BuildError("iDroidmony low-JIT patch is not UTF-8") from error
    changed = [
        line.split(" b/", 1)[1]
        for line in text.splitlines()
        if line.startswith("diff --git a/")
    ]
    if len(changed) != len(LOCAL_PATCH_CHANGED_FILES) or \
            set(changed) != LOCAL_PATCH_CHANGED_FILES:
        raise BuildError(
            "iDroidmony low-JIT patch must touch exactly "
            + ", ".join(sorted(LOCAL_PATCH_CHANGED_FILES))
        )
    for token in (
        "onf_jit_alias_low",
        "vm_region_recurse_64",
        "VM_REGION_SUBMAP_INFO_COUNT_64",
        "VM_FLAGS_FIXED",
        "ask_universal(1, at, n)",
        "0x1000000000ULL",
    ):
        if token not in text:
            raise BuildError(
                f"iDroidmony low-JIT patch is missing reviewed symbol: {token}"
            )
    for forbidden in ("mach/mach_vm.h", "mach_vm_region"):
        if forbidden in text:
            raise BuildError(
                f"iDroidmony low-JIT patch uses unavailable iOS SDK symbol: {forbidden}"
            )
    return digest


@contextmanager
def patched_source(source: Path, work: Path) -> Iterator[tuple[Path, Path, str]]:
    patch_sha = verify_local_patch()
    destination = work / "source"
    build_work = work / "build"
    if destination.exists() or destination.is_symlink():
        raise BuildError(f"iDroidmony patched source already exists: {destination}")
    try:
        run_command([
            "git", "-C", source, "worktree", "add", "--detach",
            destination, SOURCE_COMMIT,
        ])
        run_command(["git", "-C", destination, "apply", "--check", LOCAL_PATCH])
        run_command(["git", "-C", destination, "apply", LOCAL_PATCH])
        changed = run_command(
            ["git", "-C", destination, "diff", "--name-only"]
        ).decode("utf-8").splitlines()
        if len(changed) != len(LOCAL_PATCH_CHANGED_FILES) or \
                set(changed) != LOCAL_PATCH_CHANGED_FILES:
            raise BuildError(
                "iDroidmony low-JIT patch changed files outside the reviewed surface"
            )
        yield destination, build_work, patch_sha
    finally:
        if destination.exists():
            run_command([
                "git", "-C", source, "worktree", "remove", "--force", destination,
            ])


def _read_c_string(data: bytes, start: int, end: int, label: str) -> str:
    if start < 0 or start >= end or end > len(data):
        raise ValueError(f"{label} is out of bounds")
    terminator = data.find(b"\0", start, end)
    if terminator < 0:
        raise ValueError(f"{label} is not NUL terminated")
    try:
        return data[start:terminator].decode("ascii")
    except UnicodeDecodeError as error:
        raise ValueError(f"{label} is not ASCII") from error


def inspect_macho(data: bytes) -> dict[str, Any]:
    if len(data) < 32:
        raise ValueError("truncated Mach-O header")
    magic, cpu, subtype, filetype, command_count, command_size, flags, reserved = (
        struct.unpack_from("<8I", data)
    )
    if magic != 0xFEEDFACF:
        raise ValueError("expected a thin little-endian 64-bit Mach-O file")
    if cpu != CPU_TYPE_ARM64:
        raise ValueError(f"expected arm64 CPU type, got 0x{cpu:08x}")
    if subtype & CPU_SUBTYPE_MASK not in (0, 1):
        raise ValueError(f"unsupported arm64 CPU subtype: 0x{subtype:08x}")
    if filetype != MH_DYLIB:
        raise ValueError(f"expected MH_DYLIB, got file type {filetype}")
    if command_size > len(data) - 32:
        raise ValueError("Mach-O load-command table is out of bounds")
    commands_end = 32 + command_size
    position = 32
    build_versions: list[tuple[int, int, int]] = []
    install_name: str | None = None
    symbol_table: tuple[int, int, int, int] | None = None
    code_signature: tuple[int, int] | None = None
    for _ in range(command_count):
        if position + 8 > commands_end:
            raise ValueError("truncated Mach-O load command")
        command, length = struct.unpack_from("<II", data, position)
        if length < 8 or position + length > commands_end:
            raise ValueError("invalid Mach-O load-command size")
        if command == LC_BUILD_VERSION:
            if length < 24:
                raise ValueError("truncated LC_BUILD_VERSION command")
            build_versions.append(struct.unpack_from("<III", data, position + 8))
        elif command == LC_ID_DYLIB:
            if length < 24:
                raise ValueError("truncated LC_ID_DYLIB command")
            name_offset = struct.unpack_from("<I", data, position + 8)[0]
            install_name = _read_c_string(
                data,
                position + name_offset,
                position + length,
                "LC_ID_DYLIB name",
            )
        elif command == LC_SYMTAB:
            if length < 24:
                raise ValueError("truncated LC_SYMTAB command")
            if symbol_table is not None:
                raise ValueError("Mach-O has more than one LC_SYMTAB command")
            symbol_table = struct.unpack_from("<IIII", data, position + 8)
        elif command == LC_CODE_SIGNATURE:
            if length < 16:
                raise ValueError("truncated LC_CODE_SIGNATURE command")
            code_signature = struct.unpack_from("<II", data, position + 8)
        position += length
    if position != commands_end:
        raise ValueError("Mach-O load-command sizes do not match sizeofcmds")
    if len(build_versions) != 1:
        raise ValueError("Mach-O must contain exactly one LC_BUILD_VERSION command")
    platform_id, minimum, sdk = build_versions[0]
    if platform_id != PLATFORM_IOS:
        raise ValueError(
            f"machine framework must target the iOS device platform; got {platform_id}"
        )
    minimum_major = minimum >> 16
    sdk_major = sdk >> 16
    if minimum_major != MINIMUM_IOS_MAJOR:
        raise ValueError(
            f"machine framework must target iOS {MINIMUM_IOS_MAJOR}.0; "
            f"got {minimum_major}.{(minimum >> 8) & 0xFF}"
        )
    if sdk_major != SDK_MAJOR:
        raise ValueError(
            f"machine framework must be built with the iOS {SDK_MAJOR} SDK; "
            f"got SDK {sdk_major}"
        )
    if install_name != INSTALL_NAME:
        raise ValueError(
            f"machine framework install name is {install_name!r}, expected {INSTALL_NAME!r}"
        )
    if symbol_table is None:
        raise ValueError("machine framework has no exported symbol table")
    symbol_offset, symbol_count, string_offset, string_size = symbol_table
    if symbol_offset > len(data) or symbol_count > (len(data) - symbol_offset) // 16:
        raise ValueError("Mach-O symbol table is out of bounds")
    if string_offset > len(data) or string_size > len(data) - string_offset:
        raise ValueError("Mach-O string table is out of bounds")
    strings = data[string_offset:string_offset + string_size]
    exports: set[str] = set()
    for index in range(symbol_count):
        name_offset, symbol_type = struct.unpack_from(
            "<IB", data, symbol_offset + index * 16
        )
        if name_offset >= string_size:
            raise ValueError("Mach-O symbol name offset is out of bounds")
        name_end = strings.find(b"\0", name_offset)
        if name_end < 0:
            raise ValueError("Mach-O symbol name is unterminated")
        if symbol_type & 0x01 and symbol_type & 0x0E:
            try:
                exports.add(strings[name_offset:name_end].decode("utf-8"))
            except UnicodeDecodeError as error:
                raise ValueError("Mach-O symbol name is not UTF-8") from error
    missing = sorted(set(REQUIRED_EXPORTS) - exports)
    if missing:
        raise ValueError(f"machine framework is missing exports: {', '.join(missing)}")
    if code_signature is not None:
        signature_offset, signature_size = code_signature
        if signature_offset > len(data) or signature_size > len(data) - signature_offset:
            raise ValueError("LC_CODE_SIGNATURE range is out of bounds")
    return {
        "architecture": "arm64",
        "cpu_subtype": f"0x{subtype:08x}",
        "filetype": "MH_DYLIB",
        "platform": platform_id,
        "minimum_ios": f"{minimum >> 16}.{(minimum >> 8) & 0xFF}",
        "sdk": f"{sdk >> 16}.{(sdk >> 8) & 0xFF}",
        "install_name": install_name,
        "code_signature": code_signature is not None,
        "exports": list(REQUIRED_EXPORTS),
    }


def validate_info_plist(framework: Path) -> dict[str, Any]:
    path = framework / "Info.plist"
    try:
        metadata = path.lstat()
    except OSError as error:
        raise BuildError(f"machine.framework has no Info.plist: {error}") from error
    if not stat.S_ISREG(metadata.st_mode):
        raise BuildError("machine.framework Info.plist is not a regular file")
    try:
        info = plistlib.loads(path.read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError) as error:
        raise BuildError(f"machine.framework Info.plist is invalid: {error}") from error
    if not isinstance(info, dict):
        raise BuildError("machine.framework Info.plist is not a dictionary")
    expected = {
        "CFBundleExecutable": EXECUTABLE_NAME,
        "CFBundleIdentifier": BUNDLE_IDENTIFIER,
        "CFBundleName": EXECUTABLE_NAME,
        "CFBundlePackageType": "FMWK",
        "CFBundleShortVersionString": "1.0",
        "CFBundleVersion": "1",
        "MinimumOSVersion": f"{MINIMUM_IOS_MAJOR}.0",
        "CFBundleSupportedPlatforms": ["iPhoneOS"],
    }
    mismatches = [
        key for key, value in expected.items() if info.get(key) != value
    ]
    if mismatches:
        raise BuildError(
            "machine.framework Info.plist has invalid fields: "
            + ", ".join(sorted(mismatches))
        )
    return {
        "bundle_identifier": info["CFBundleIdentifier"],
        "executable": info["CFBundleExecutable"],
        "minimum_os": info["MinimumOSVersion"],
        "supported_platforms": list(info["CFBundleSupportedPlatforms"]),
    }


def collect_framework_tree(framework: Path) -> tuple[list[dict[str, Any]], str]:
    entries: list[dict[str, Any]] = []
    digest = hashlib.sha256()
    paths = sorted(framework.rglob("*"), key=lambda path: path.relative_to(framework).as_posix())
    for path in paths:
        relative = path.relative_to(framework).as_posix()
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            raise BuildError(f"machine.framework contains a symlink: {relative}")
        if stat.S_ISDIR(metadata.st_mode):
            raise BuildError(f"machine.framework contains an unexpected directory: {relative}")
        if not stat.S_ISREG(metadata.st_mode):
            raise BuildError(f"machine.framework contains a special file: {relative}")
        mode = stat.S_IMODE(metadata.st_mode)
        file_hash = sha256_file(path)
        digest.update(f"f 0{mode:o} {relative} {file_hash}\n".encode("utf-8"))
        entries.append({
            "path": relative,
            "size_bytes": metadata.st_size,
            "mode": f"{mode:04o}",
            "sha256": file_hash,
        })
    names = {entry["path"] for entry in entries}
    if names != EXPECTED_FRAMEWORK_FILES:
        raise BuildError(
            "machine.framework must contain exactly machine and Info.plist; got "
            + ", ".join(sorted(names))
        )
    return entries, digest.hexdigest()


def validate_framework(framework: Path) -> dict[str, Any]:
    try:
        framework = Path(framework)
        metadata = framework.lstat()
        if not stat.S_ISDIR(metadata.st_mode) or stat.S_ISLNK(metadata.st_mode):
            raise BuildError(f"machine.framework is not a regular directory: {framework}")
        files, tree_hash = collect_framework_tree(framework)
        binary = framework / EXECUTABLE_NAME
        data = binary.read_bytes()
        try:
            macho = inspect_macho(data)
        except ValueError as error:
            raise BuildError(f"invalid machine.framework binary: {error}") from error
        info = validate_info_plist(framework)
        return {
            "framework_name": FRAMEWORK_NAME,
            "binary_size_bytes": len(data),
            "binary_sha256": sha256_bytes(data),
            "info_plist_sha256": sha256_file(framework / "Info.plist"),
            "tree_sha256": tree_hash,
            "files": files,
            "info": info,
            "macho": macho,
        }
    except OSError as error:
        raise BuildError(f"could not validate machine.framework: {error}") from error


def publish_framework(source: Path, destination: Path) -> None:
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise BuildError(f"output framework already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(
        tempfile.mkdtemp(prefix=".machine.framework-", dir=destination.parent)
    )
    temporary_framework = temporary / FRAMEWORK_NAME
    try:
        shutil.copytree(source, temporary_framework, symlinks=False)
        validate_framework(temporary_framework)
        os.replace(temporary_framework, destination)
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def write_receipt(receipt: Path, report: dict[str, Any]) -> None:
    receipt.parent.mkdir(parents=True, exist_ok=True)
    temporary = receipt.with_name(f".{receipt.name}.tmp-{os.getpid()}")
    try:
        temporary.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        os.replace(temporary, receipt)
    finally:
        temporary.unlink(missing_ok=True)


def build(
    source: Path,
    work: Path,
    output: Path,
    receipt: Path,
    *,
    platform_name: str | None = None,
    machine: str | None = None,
) -> dict[str, Any]:
    ensure_macos_arm64(platform_name, machine)
    source = Path(source).resolve(strict=True)
    source_info = verify_source(source)
    verify_local_patch()
    toolchain = validate_xcode27()
    work = Path(work).resolve()
    if work.exists():
        if not work.is_dir() or work.is_symlink():
            raise BuildError(f"engine work path is not a regular directory: {work}")
        if any(work.iterdir()):
            raise BuildError(f"engine work directory must be empty: {work}")
    else:
        work.mkdir(parents=True)
    output = Path(output).resolve()
    receipt = Path(receipt).resolve()
    with patched_source(source, work) as (patched, build_work, local_patch_sha):
        command = ["sh", patched / ENGINE_SCRIPT_RELATIVE, build_work, "ios"]
        run_command(command, cwd=patched, capture=False)
        built_framework = build_work / FRAMEWORK_NAME
        validate_framework(built_framework)
        publish_framework(built_framework, output)
    validated = validate_framework(output)
    report: dict[str, Any] = {
        "schema": 1,
        "scope": (
            "pinned iDroidmony iOS arm64 machine.framework; built on macOS, "
            "framework not executed and no guest boot claimed"
        ),
        "source_repository": SOURCE_REPOSITORY,
        "source_commit": source_info["commit"],
        "engine_tree_git_sha1": source_info["engine_tree_git_sha1"],
        "local_patch": {
            "path": LOCAL_PATCH.relative_to(ROOT).as_posix(),
            "sha256": local_patch_sha,
            "changed_files": sorted(LOCAL_PATCH_CHANGED_FILES),
        },
        "source_files": source_info["files"],
        "upstream": {
            "windowsios": {
                "repository": WINDOWSIOS_REPOSITORY,
                "commit": source_info["windowsios_commit"],
            },
            "virglrenderer": {
                "repository": VIRGLRENDERER_REPOSITORY,
                "commit": source_info["virglrenderer_commit"],
            },
        },
        "build": {
            "platform": "macOS",
            "runner": "xcode-27",
            "arch": "arm64",
            "xcode": toolchain["xcode"],
            "iphoneos_sdk": toolchain["iphoneos_sdk"],
            "command_template": [
                "sh",
                ENGINE_SCRIPT_RELATIVE.as_posix(),
                "<work>",
                "ios",
            ],
        },
        "framework": validated,
        "framework_built": True,
        "guest_executed": False,
        "guest_execution_proven": False,
        "ios_userspace_booted": False,
    }
    write_receipt(receipt, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source",
        required=True,
        type=Path,
        help=f"iDroidmony checkout at {SOURCE_COMMIT}",
    )
    parser.add_argument(
        "--work",
        required=True,
        type=Path,
        help="empty isolated directory used by ios/engine/engine.sh",
    )
    parser.add_argument(
        "--output",
        required=True,
        type=Path,
        help="destination path for the machine.framework directory",
    )
    parser.add_argument(
        "--receipt",
        required=True,
        type=Path,
        help="deterministic JSON build receipt path",
    )
    args = parser.parse_args(argv)
    try:
        report = build(args.source, args.work, args.output, args.receipt)
    except (BuildError, OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"iDroidmony engine framework build failed: {error}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
