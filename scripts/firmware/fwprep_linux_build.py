#!/usr/bin/env python3
"""Build the pinned iDroid fwprep as a static Linux/arm64 guest executable.

The build runs on the public Xcode 27 macOS host. Go and Zig cross-compile the
tool for Linux/musl; the produced ELF is intended to run inside Kernarium's
generic Linux guest, where fwprep can execute the Linux ikernel to format APFS.
This script does not run Linux, WSL, ikernel, fwprep, or iOS guest code.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))
IDROID = LOCK["ios_userspace"]["ikernel"]
ZLIB = LOCK["ios_userspace"]["fwprep_zlib"]
PATCH = ROOT / "scripts/firmware/fwprep_xr_22h401.patch"
PATCH_SHA256 = "b5bd904e7f45cceb36cfccc9a95b8cfc3fca212129f322f2a26aef2bf25d0bdd"
GO_MAJOR_MINOR = (1, 26)
ZIG_VERSION = "0.14.1"


class BuildError(RuntimeError):
    pass


def command(args: list[str | Path], *, cwd: Path | None = None,
            capture: bool = False, env: dict[str, str] | None = None) -> str:
    rendered = [str(arg) for arg in args]
    print("+", " ".join(rendered[:12]) + (" …" if len(rendered) > 12 else ""), flush=True)
    result = subprocess.run(
        rendered,
        cwd=cwd,
        env=env,
        check=False,
        text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )
    if result.returncode:
        output = (result.stdout or "")[-8000:] if capture else ""
        raise BuildError(f"Command failed ({result.returncode}): {' '.join(rendered[:5])}\n{output}")
    return result.stdout or ""


def sha256_file(path: Path) -> str:
    normalized = path.read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(normalized).hexdigest()


def signature_policy_report() -> dict[str, Any]:
    guest = LOCK["ios_userspace"]["guest"]
    if guest.get("guest_signature_verification") is not False or \
            guest.get("apple_boot_authorization_required") is not False or \
            guest.get("signature_policy") != "skipped-idroid-parity":
        raise BuildError("fwprep must retain the iDroid metadata-only signature policy")
    return {
        "guest_signature_verification": False,
        "apple_boot_authorization_required": False,
        "signature_policy": "skipped-idroid-parity",
    }


def inspect_static_linux_aarch64_elf(data: bytes) -> dict[str, Any]:
    """Reject host binaries, dynamic loaders and shared-library dependencies."""
    if len(data) < 64 or data[:4] != b"\x7fELF":
        raise ValueError("fwprep is not an ELF executable")
    if data[4] != 2 or data[5] != 1 or data[6] != 1:
        raise ValueError("fwprep must be ELF64 little-endian version 1")
    elf_type = int.from_bytes(data[16:18], "little")
    machine = int.from_bytes(data[18:20], "little")
    if machine != 183 or elf_type not in (2, 3):
        raise ValueError("fwprep must target AArch64 Linux")
    program_offset = int.from_bytes(data[32:40], "little")
    entry_size = int.from_bytes(data[54:56], "little")
    count = int.from_bytes(data[56:58], "little")
    if entry_size < 56 or not 1 <= count <= 4096:
        raise ValueError("fwprep has an invalid ELF64 program table")
    if program_offset > len(data) or entry_size * count > len(data) - program_offset:
        raise ValueError("fwprep program table is outside the executable")
    loads = 0
    dynamic_ranges: list[tuple[int, int]] = []
    for index in range(count):
        position = program_offset + index * entry_size
        kind = int.from_bytes(data[position:position + 4], "little")
        if kind == 1:
            loads += 1
        elif kind == 3:
            raise ValueError("fwprep has PT_INTERP and needs a Linux dynamic loader")
        elif kind == 2:
            offset = int.from_bytes(data[position + 8:position + 16], "little")
            size = int.from_bytes(data[position + 32:position + 40], "little")
            if offset > len(data) or size > len(data) - offset:
                raise ValueError("fwprep dynamic table is out of bounds")
            dynamic_ranges.append((offset, size))
    if loads == 0:
        raise ValueError("fwprep has no PT_LOAD segment")
    needed: list[int] = []
    for offset, size in dynamic_ranges:
        if size % 16:
            raise ValueError("fwprep dynamic table has invalid entry sizing")
        for position in range(offset, offset + size, 16):
            tag = int.from_bytes(data[position:position + 8], "little", signed=True)
            if tag == 0:
                break
            if tag == 1:
                needed.append(int.from_bytes(data[position + 8:position + 16], "little"))
    if needed:
        raise ValueError("fwprep has DT_NEEDED libraries and is not self-contained")
    return {
        "class": "ELF64",
        "endian": "little",
        "type": "ET_EXEC" if elf_type == 2 else "ET_DYN",
        "machine": "EM_AARCH64",
        "target": "aarch64-linux-musl",
        "pt_interp": False,
        "dt_needed": [],
    }


def validate_host() -> tuple[str, str, Path]:
    if platform.system() != "Darwin":
        raise BuildError("fwprep guest cross-build is restricted to the Xcode 27 macOS host")
    xcode = command(["xcodebuild", "-version"], capture=True)
    if not re.search(r"^Xcode 27\.", xcode, re.MULTILINE):
        raise BuildError("Xcode 27 is required")
    go = command(["go", "version"], capture=True).strip()
    match = re.search(r"\bgo(\d+)\.(\d+)(?:\.\d+)?\b", go)
    if not match or tuple(map(int, match.groups())) != GO_MAJOR_MINOR:
        raise BuildError(f"Go 1.26 is required, got: {go or 'no output'}")
    zig = command(["zig", "version"], capture=True).strip()
    if zig != ZIG_VERSION:
        raise BuildError(f"Zig {ZIG_VERSION} is required, got: {zig or 'no output'}")
    zig_path = Path(shutil.which("zig") or "")
    if not zig_path.is_file():
        raise BuildError("zig is not on PATH")
    return xcode.splitlines()[0].strip(), go, zig_path.resolve()


def verify_source(source: Path) -> str:
    source = source.resolve(strict=True)
    if not (source / "tools/fwprep/install.go").is_file():
        raise BuildError(f"iDroid checkout lacks tools/fwprep: {source}")
    commit = command(["git", "-C", source, "rev-parse", "HEAD"], capture=True).strip()
    if commit != IDROID["commit"]:
        raise BuildError(f"iDroid source pin mismatch: expected {IDROID['commit']}, got {commit}")
    if command(["git", "-C", source, "status", "--porcelain", "--untracked-files=no"], capture=True).strip():
        raise BuildError("iDroid source checkout is modified; refusing to apply the fwprep patch")
    patch_hash = sha256_file(PATCH)
    if patch_hash != PATCH_SHA256:
        raise BuildError("fwprep 22H401 source patch checksum mismatch")
    return commit


def apply_source_patch(build_root: Path) -> None:
    environment = dict(os.environ)
    ceilings = [str(build_root.parent)]
    inherited = environment.get("GIT_CEILING_DIRECTORIES")
    if inherited:
        ceilings.append(inherited)
    environment["GIT_CEILING_DIRECTORIES"] = os.pathsep.join(ceilings)
    command(["git", "apply", "--check", PATCH], cwd=build_root, env=environment)
    command(["git", "apply", PATCH], cwd=build_root, env=environment)
    install_source = build_root / "tools/fwprep/install.go"
    if '"iPhone11,8-22H401"' not in install_source.read_text(encoding="utf-8"):
        raise BuildError("fwprep source patch did not apply to the nested build copy")


def run_fwprep_host_tests(build_root: Path, env: dict[str, str]) -> int:
    test_command = ["./with-apfs.sh", "test", "./..."]
    for attempt in range(1, 3):
        try:
            output = command(test_command, cwd=build_root, env=env, capture=True)
        except BuildError as error:
            failure = str(error)
            match = re.search(
                r"TestDMGVolumes/APFS.*?hdiutil \[detach -quiet ([^\]]+)\]: exit status 16",
                failure,
                re.DOTALL,
            )
            if attempt != 1 or not match:
                raise
            mountpoint = Path(match.group(1))
            temporary_root = Path(tempfile.gettempdir()).resolve()
            resolved_mountpoint = mountpoint.resolve()
            try:
                resolved_mountpoint.relative_to(temporary_root)
            except ValueError as path_error:
                raise BuildError(
                    "fwprep APFS test reported a detach failure outside the temporary directory"
                ) from path_error
            if mountpoint.name != "mnt" or not any(
                    parent.name.startswith("TestDMGVolumes")
                    for parent in mountpoint.parents):
                raise BuildError("fwprep APFS test reported an unexpected mountpoint") from error
            print(failure, flush=True)
            print("Retrying fwprep tests after force-detaching the failed APFS fixture", flush=True)
            command(["hdiutil", "detach", "-quiet", "-force", resolved_mountpoint], capture=True)
            time.sleep(2)
            continue
        if output:
            print(output, end="", flush=True)
        return attempt
    raise BuildError("fwprep host tests exhausted the APFS detach retry")


def _make_zig_cc_wrapper(work: Path, zig: Path) -> Path:
    wrapper = work / "aarch64-linux-musl-cc"
    wrapper.write_text(
        "#!/bin/sh\nexec \"" + str(zig).replace("\"", "\\\"") +
        "\" cc -target aarch64-linux-musl -static \"$@\"\n",
        encoding="utf-8",
        newline="\n",
    )
    wrapper.chmod(0o755)
    return wrapper


def build(source: Path, work: Path, output: Path, receipt: Path,
          zlib_prefix: Path) -> dict[str, Any]:
    xcode, go_version, zig = validate_host()
    commit = verify_source(source)
    work = work.resolve()
    output = output.resolve()
    receipt = receipt.resolve()
    zlib_prefix = zlib_prefix.resolve(strict=True)
    zlib_header = zlib_prefix / "include/zlib.h"
    zlib_config_header = zlib_prefix / "include/zconf.h"
    zlib_library = zlib_prefix / "lib/libz.a"
    if not all(path.is_file() for path in (zlib_header, zlib_config_header, zlib_library)):
        raise BuildError(f"static Linux zlib prefix is incomplete: {zlib_prefix}")
    work.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    build_root = work / "fwprep-src"
    if build_root.exists():
        shutil.rmtree(build_root)
    (build_root / "tools").mkdir(parents=True)
    shutil.copytree(source / "tools/fwprep", build_root / "tools/fwprep")
    apply_source_patch(build_root)

    host_test_environment = dict(os.environ)
    for variable in (
        "GOOS", "GOARCH", "GOARM64", "CC", "CXX", "CGO_CFLAGS",
        "CGO_CPPFLAGS", "CGO_CXXFLAGS", "CGO_LDFLAGS", "GOFLAGS",
    ):
        host_test_environment.pop(variable, None)
    host_test_environment["CGO_ENABLED"] = "1"
    test_attempts = run_fwprep_host_tests(
        build_root / "tools/fwprep", host_test_environment)

    wrapper = _make_zig_cc_wrapper(work, zig)
    environment = dict(os.environ)
    environment.update({
        "CGO_ENABLED": "1",
        "GOOS": "linux",
        "GOARCH": "arm64",
        "GOARM64": "v8.0",
        "CC": str(wrapper),
        "CGO_LDFLAGS": f"-L{zlib_prefix / 'lib'} -static",
        "CGO_CFLAGS": f"-I{zlib_prefix / 'include'} -O2",
        "CGO_CPPFLAGS": "-D_GNU_SOURCE",
        "CGO_CXXFLAGS": "-O2",
        "GOFLAGS": "-trimpath",
    })
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fwprep-build-") as temporary:
        temporary_output = Path(temporary) / "fwprep"
        command([
            "./with-apfs.sh", "build", "-trimpath",
            "-ldflags=-s -w -linkmode=external -extldflags=-static",
            "-o", temporary_output, ".",
        ], cwd=build_root / "tools/fwprep", env=environment)
        data = temporary_output.read_bytes()
        elf = inspect_static_linux_aarch64_elf(data)
        shutil.copy2(temporary_output, output)

    report = {
        "schema": 1,
        "scope": "static ARM64 Linux fwprep guest executable; built on xcode-27, not run",
        "source_repository": IDROID["repository"],
        "source_commit": commit,
        "source_patch": {
            "path": "scripts/firmware/fwprep_xr_22h401.patch",
            "sha256": PATCH_SHA256,
            "purpose": "iPhone11,8 22H401 alias, bounded dyld cache repair, and best-effort Clock poster quarantine",
        },
        "patch_tests": {
            "command": "./with-apfs.sh test ./...",
            "passed": True,
            "attempts": test_attempts,
        },
        "host": xcode,
        "go": go_version,
        "zig_version": ZIG_VERSION,
        "target": "aarch64-linux-musl",
        "zlib": {
            "version": ZLIB["version"],
            "source_commit": ZLIB["commit"],
            "static_library_sha256": hashlib.sha256(zlib_library.read_bytes()).hexdigest(),
        },
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "elf": elf,
        "android_runtime_built": False,
        "guest_execution_proven": False,
        "ios_userspace_boot_proven": False,
        **signature_policy_report(),
    }
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="exact pinned iDroid source checkout")
    parser.add_argument("--zlib-prefix", required=True, type=Path,
                        help="prefix containing static AArch64 Linux zlib headers and libz.a")
    parser.add_argument("--work", type=Path, default=Path("build/ios-userspace/fwprep"))
    parser.add_argument("--output", type=Path, default=Path("build/ios-userspace/fwprep/fwprep"))
    parser.add_argument("--receipt", type=Path, default=Path("build/ios-userspace/fwprep/fwprep-build.json"))
    args = parser.parse_args(argv)
    try:
        report = build(args.source, args.work, args.output, args.receipt, args.zlib_prefix)
    except (BuildError, OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"fwprep Linux build failed: {error}\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
