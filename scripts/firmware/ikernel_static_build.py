#!/usr/bin/env python3
"""Build iDroid's static arm64 ikernel ELF for the generic Kernarium Linux guest.

This uses Android NDK only as a cross-compiler/toolchain. It does not build or
boot an Android operating system. The output is a Linux ELF intended to execute
as `/usr/local/bin/ikernel` inside a Kernarium Linux root filesystem.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))
IKERNEL_LOCK = LOCK["ios_userspace"]["ikernel"]
PANEL_PATCH = ROOT / "scripts/firmware/ikernel-panel-vsock.patch"
NDK_REVISION = str(IKERNEL_LOCK.get("ndk_revision", "29.0.14206865"))
ANDROID_API = int(IKERNEL_LOCK.get("android_api", 33))


class BuildError(RuntimeError):
    pass


def command(args: list[str | Path], *, cwd: Path | None = None,
            capture: bool = False, env: dict[str, str] | None = None) -> str:
    rendered = [str(arg) for arg in args]
    print("+", " ".join(rendered[:10]) + (" …" if len(rendered) > 10 else ""), flush=True)
    result = subprocess.run(
        rendered, cwd=cwd, env=env, check=False, text=True,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
    )
    if result.returncode:
        output = (result.stdout or "")[-6000:] if capture else ""
        raise BuildError(f"Command failed ({result.returncode}): {' '.join(rendered[:4])}\n{output}")
    return result.stdout or ""


def validate_host() -> str:
    if platform.system() != "Darwin" or platform.machine().lower() not in ("arm64", "aarch64"):
        raise BuildError("ikernel build is restricted to the Apple Silicon xcode-27 host")
    xcode = command(["xcodebuild", "-version"], capture=True)
    if not re.search(r"^Xcode 27\.", xcode, re.MULTILINE):
        raise BuildError("Xcode 27 is required to build this iOS-targeted guest payload")
    return xcode.splitlines()[0].strip()


def verify_source(source: Path) -> str:
    source = source.resolve()
    if not (source / "CMakeLists.txt").is_file() or not (source / "kernel/main.cpp").is_file():
        raise BuildError(f"not an iDroid checkout containing ikernel: {source}")
    commit = command(["git", "-C", source, "rev-parse", "HEAD"], capture=True).strip()
    if commit != IKERNEL_LOCK["commit"]:
        raise BuildError(f"iDroid source pin mismatch: expected {IKERNEL_LOCK['commit']}, got {commit}")
    dirty = command(["git", "-C", source, "status", "--porcelain", "--untracked-files=no"], capture=True)
    if dirty.strip():
        raise BuildError("iDroid checkout has modified tracked files")
    return commit


def checkout_source(work: Path) -> Path:
    destination = work / "sources" / "idroid-ikernel"
    if destination.exists():
        commit = verify_source(destination)
        if commit != IKERNEL_LOCK["commit"]:
            raise BuildError("existing iDroid source checkout is not the locked revision")
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    command(["git", "clone", "--no-checkout", IKERNEL_LOCK["repository"], destination])
    command(["git", "-C", destination, "fetch", "--depth=1", "origin", IKERNEL_LOCK["commit"]])
    command(["git", "-C", destination, "checkout", "--detach", IKERNEL_LOCK["commit"]])
    verify_source(destination)
    return destination


@contextmanager
def patched_source(source: Path, work: Path):
    """Create an isolated pinned-source worktree with only the hostlink vsock patch."""
    if not PANEL_PATCH.is_file():
        raise BuildError(f"missing reviewed iDroid panel-vsock patch: {PANEL_PATCH}")
    patch_bytes = PANEL_PATCH.read_bytes()
    if not patch_bytes.startswith(b"diff --git a/kernel/hostlink.cpp"):
        raise BuildError("iDroid panel-vsock patch does not begin at the expected pinned file")
    patch_sha = hashlib.sha256(patch_bytes).hexdigest()
    destination = work / "ikernel-panel-vsock-source"
    if destination.exists():
        # A prior interrupted build may leave a linked worktree. Remove it
        # through git so the pinned source's administrative metadata stays valid.
        command(["git", "-C", source, "worktree", "remove", "--force", destination])
    command(["git", "-C", source, "worktree", "add", "--detach", destination,
             IKERNEL_LOCK["commit"]])
    try:
        command(["git", "-C", destination, "apply", "--check", PANEL_PATCH])
        command(["git", "-C", destination, "apply", PANEL_PATCH])
        changed = command(["git", "-C", destination, "diff", "--name-only"], capture=True)
        expected = {"kernel/hostlink.cpp", "kernel/hostlink.h", "kernel/main.cpp"}
        if set(changed.splitlines()) != expected:
            raise BuildError("panel-vsock patch changed files outside the reviewed hostlink surface")
        yield destination, patch_sha
    except BaseException:
        raise
    finally:
        if destination.exists():
            command(["git", "-C", source, "worktree", "remove", "--force", destination])


def resolve_ndk(explicit: Path | None) -> tuple[Path, str]:
    candidates = [explicit] if explicit else []
    for variable in ("ANDROID_NDK_ROOT", "ANDROID_NDK_HOME", "ANDROID_NDK"):
        value = os.environ.get(variable, "").strip()
        if value:
            candidates.append(Path(value))
    for candidate in candidates:
        if candidate is None:
            continue
        path = candidate.expanduser().resolve()
        properties = path / "source.properties"
        toolchain = path / "build/cmake/android.toolchain.cmake"
        clang = path / "toolchains/llvm/prebuilt/darwin-x86_64/bin/aarch64-linux-android33-clang++"
        if not all(item.is_file() for item in (properties, toolchain, clang)):
            continue
        match = re.search(r"^Pkg\.Revision\s*=\s*(\S+)\s*$", properties.read_text(encoding="utf-8"), re.MULTILINE)
        revision = match.group(1) if match else ""
        if revision != NDK_REVISION:
            raise BuildError(f"Android NDK revision mismatch: expected {NDK_REVISION}, got {revision or 'unknown'}")
        return path, revision
    raise BuildError(
        f"Install Android NDK {NDK_REVISION} on the macOS xcode-27 runner and set ANDROID_NDK_ROOT"
    )


def inspect_static_aarch64_elf(data: bytes) -> dict[str, Any]:
    """Validate a Linux AArch64 ELF without depending on host readelf."""
    if len(data) < 64 or data[:4] != b"\x7fELF":
        raise ValueError("ikernel is not an ELF file")
    if data[4] != 2 or data[5] != 1 or data[6] != 1:
        raise ValueError("ikernel must be ELF64 little-endian version 1")
    elf_type = int.from_bytes(data[16:18], "little")
    machine = int.from_bytes(data[18:20], "little")
    if machine != 183 or elf_type not in (2, 3):
        raise ValueError("ikernel must be an executable/shared-position-independent AArch64 ELF")
    program_offset = int.from_bytes(data[32:40], "little")
    program_entry_size = int.from_bytes(data[54:56], "little")
    program_count = int.from_bytes(data[56:58], "little")
    if program_entry_size < 56 or program_count == 0 or program_count > 4096:
        raise ValueError("ikernel has an invalid ELF64 program-header table")
    table_size = program_entry_size * program_count
    if program_offset > len(data) or table_size > len(data) - program_offset:
        raise ValueError("ikernel program-header table is out of bounds")

    dynamic_ranges: list[tuple[int, int]] = []
    for index in range(program_count):
        position = program_offset + index * program_entry_size
        kind = int.from_bytes(data[position:position + 4], "little")
        file_offset = int.from_bytes(data[position + 8:position + 16], "little")
        file_size = int.from_bytes(data[position + 32:position + 40], "little")
        if kind == 3:
            raise ValueError("ikernel has PT_INTERP and depends on a guest dynamic loader")
        if kind == 2:
            if file_offset > len(data) or file_size > len(data) - file_offset:
                raise ValueError("ikernel dynamic table is out of bounds")
            dynamic_ranges.append((file_offset, file_size))

    needed: list[int] = []
    for offset, size in dynamic_ranges:
        if size % 16:
            raise ValueError("ikernel dynamic table has malformed entry sizing")
        for position in range(offset, offset + size, 16):
            tag = int.from_bytes(data[position:position + 8], "little", signed=True)
            if tag == 0:
                break
            if tag == 1:  # DT_NEEDED
                needed.append(int.from_bytes(data[position + 8:position + 16], "little"))
    if needed:
        raise ValueError("ikernel has DT_NEEDED entries and is not self-contained")
    return {
        "class": "ELF64",
        "endian": "little",
        "type": "ET_EXEC" if elf_type == 2 else "ET_DYN",
        "machine": "EM_AARCH64",
        "pt_interp": False,
        "dt_needed": [],
    }


def signature_policy_report() -> dict[str, Any]:
    guest = LOCK["ios_userspace"]["guest"]
    if guest.get("guest_signature_verification") is not False or \
            guest.get("apple_boot_authorization_required") is not False or \
            guest.get("signature_policy") != "skipped-idroid-parity":
        raise BuildError("ikernel must retain the iDroid metadata-only signature policy")
    return {
        "guest_signature_verification": False,
        "apple_boot_authorization_required": False,
        "signature_policy": "skipped-idroid-parity",
    }


def build(work: Path, output: Path, receipt: Path, *, source: Path | None = None,
          ndk: Path | None = None) -> dict[str, Any]:
    xcode = validate_host()
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    repo = (source.resolve() if source else checkout_source(work))
    commit = verify_source(repo)
    ndk_root, ndk_revision = resolve_ndk(ndk)
    ndk_clang = ndk_root / "toolchains/llvm/prebuilt/darwin-x86_64/bin/aarch64-linux-android33-clang++"
    command([ndk_clang, "--version"])
    build_dir = work / "ikernel-android-arm64-build"
    binary = build_dir / "ikernel"
    toolchain = ndk_root / "build/cmake/android.toolchain.cmake"
    with patched_source(repo, work) as (patched_repo, patch_sha):
        command([
            "cmake", "-S", patched_repo, "-B", build_dir, "-G", "Ninja",
            "-DCMAKE_BUILD_TYPE=Release",
            f"-DCMAKE_TOOLCHAIN_FILE={toolchain}",
            "-DANDROID_ABI=arm64-v8a",
            f"-DANDROID_PLATFORM=android-{ANDROID_API}",
        ])
        command(["cmake", "--build", build_dir, "--target", "ikernel", "--parallel"])
        if not binary.is_file():
            raise BuildError("CMake did not produce the ikernel executable")
        data = binary.read_bytes()
        elf = inspect_static_aarch64_elf(data)
        output = output.resolve()
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(binary, output)
        digest = hashlib.sha256(data).hexdigest()
        report: dict[str, Any] = {
            "schema": 1,
            "scope": "static ARM64 ikernel Linux ELF for Kernarium's generic Linux guest; toolchain only, no Android OS built or run",
            "source_repository": IKERNEL_LOCK["repository"],
            "source_commit": commit,
            "ndk_revision": ndk_revision,
            "android_api": ANDROID_API,
            "panel_transport_patch": {
                "path": str(PANEL_PATCH.relative_to(ROOT)),
                "sha256": patch_sha,
                "feature": "ikernel --panel-vsock-port for Kernarium Linux connect_vsock",
                "changed_files": ["kernel/hostlink.cpp", "kernel/hostlink.h", "kernel/main.cpp"],
            },
            "target": "aarch64-linux-android",
            "host": xcode,
            "artifact": str(output),
            "size_bytes": len(data),
            "sha256": digest,
            "elf": elf,
            "android_guest_built": False,
            "guest_execution_proven": False,
            "ios_userspace_boot_proven": False,
            **signature_policy_report(),
        }
        receipt = receipt.resolve()
        receipt.parent.mkdir(parents=True, exist_ok=True)
        receipt.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=Path("build/ikernel-static"))
    parser.add_argument("--source", type=Path, help="optional exact pinned iDroid checkout")
    parser.add_argument("--ndk", type=Path, help="Android NDK root; defaults to ANDROID_NDK_ROOT")
    parser.add_argument("--output", type=Path, default=Path("build/ikernel-static/ikernel"))
    parser.add_argument("--receipt", type=Path, default=Path("build/ikernel-static/ikernel-build.json"))
    args = parser.parse_args(argv)
    try:
        report = build(args.work, args.output, args.receipt, source=args.source, ndk=args.ndk)
    except (BuildError, OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"ikernel static build failed: {error}\n")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
