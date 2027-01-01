#!/usr/bin/env python3
"""Build iDroidmony's pinned Linux 6.12.123 arm64 guest kernel on macOS.

The builder mirrors ``ios/guest/kernel.sh`` from iDroidmony, adds the
``CONFIG_CROSS_MEMORY_ATTACH=y`` requirement used by iDroid's process_vm_*
paths, and emits a deterministic raw arm64 ``Image`` receipt. It does not boot
the guest or run any iDroid/iDroidmony userspace.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from typing import Any, Callable, Iterable


SOURCE_REPOSITORY = "https://github.com/ZONGRUICHD-Rd/iDroidmony.git"
SOURCE_COMMIT = "62febf8785e284c35c9a34c37574fe19164ed7cd"
KERNEL_VERSION = "6.12.123"
KERNEL_TARBALL = f"linux-{KERNEL_VERSION}.tar.xz"
KERNEL_URL = f"https://cdn.kernel.org/pub/linux/kernel/v6.x/{KERNEL_TARBALL}"
KERNEL_SHA256 = "392e4f76ff9c70efabf4dc6d35ed340934b8b8c58e1c02fe8e19c53d842d37d5"

PATCH_RELATIVE = Path("ios/guest/kernel.patch")
CONFIG_RELATIVE = Path("ios/guest/kernel.config")
SLOW_RELATIVE = Path("ios/guest/slow.c")
PATCH_SHA256 = "e206d23afbb09a7a4de023edee2cfd40b03a267f027f97e9dc3dfe09335a926f"
CONFIG_SHA256 = "92d17f40de568dd191747da11114cc076f1618ec168996ccf6a2025f14723a53"
SLOW_SHA256 = "8f5ee03ef4509e0ab09010ca743eaca6645c3b159850d3a843ac9968ff2acd6a"
PATCH_CHANGED_FILES = frozenset({
    "arch/arm64/Kconfig",
    "arch/arm64/include/asm/tlbflush.h",
    "arch/arm64/mm/context.c",
    "drivers/gpu/drm/virtio/virtgpu_ioctl.c",
    "drivers/gpu/drm/virtio/virtgpu_vram.c",
})

FORCED_CONFIG = {"CONFIG_CROSS_MEMORY_ATTACH": "y"}
REQUIRED_CONFIG = {
    "CONFIG_BLK_DEV_INITRD": "y",
    "CONFIG_CROSS_MEMORY_ATTACH": "y",
    "CONFIG_DEVTMPFS": "y",
    "CONFIG_EXT4_FS": "y",
    "CONFIG_NET": "y",
    "CONFIG_PCI": "y",
    "CONFIG_RD_GZIP": "y",
    "CONFIG_SERIAL_AMBA_PL011": "y",
    "CONFIG_UNIX": "y",
    "CONFIG_VIRTIO_BLK": "y",
    "CONFIG_VIRTIO_CONSOLE": "y",
    "CONFIG_VIRTIO_PCI": "y",
    "CONFIG_EROFS_FS": "y",
    "CONFIG_SECCOMP": "y",
    "CONFIG_SECCOMP_FILTER": "y",
    "CONFIG_USERFAULTFD": "y",
    "CONFIG_MEMFD_CREATE": "y",
    "CONFIG_NAMESPACES": "y",
}
ARM64_IMAGE_MAGIC = 0x644D5241
ARM64_IMAGE_HEADER_BYTES = 64
MIN_IMAGE_BYTES = 1 << 20
MAX_IMAGE_BYTES = 256 << 20
DEFAULT_JOBS = 8
STAMP_NAME = ".idroidmony-kernel-source.json"
SORTTABLE_MAKEFILE = "scripts/Makefile"
SORTTABLE_FLAGS_LINE = "HOSTCFLAGS_sorttable.o = -I$(srctree)/tools/include"
SORTTABLE_COMPAT_FLAG = "-Wno-incompatible-pointer-types"
MODPOST_FILE2ALIAS = "scripts/mod/file2alias.c"
MODPOST_UUID_TYPEDEF = "typedef struct {\n\t__u8 b[16];\n} uuid_t;"
MODPOST_UUID_RENAMED_TYPEDEF = "typedef struct {\n\t__u8 b[16];\n} modpost_uuid_t;"
MODPOST_UUID_MACRO = "#define uuid_t modpost_uuid_t\n"
MODPOST_UUID_UNDEF = "#undef uuid_t\n"
MODPOST_DEVICETABLE_INCLUDE = '#include "../../include/linux/mod_devicetable.h"'


class BuildError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    with path.open("rb") as contents:
        return hashlib.file_digest(contents, "sha256").hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical_text_bytes(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def run_command(argv: Iterable[str | Path], *, cwd: Path | None = None,
                env: dict[str, str] | None = None, input_data: bytes | None = None,
                capture: bool = True) -> bytes:
    rendered = [str(part) for part in argv]
    try:
        result = subprocess.run(
            rendered, cwd=str(cwd) if cwd is not None else None, env=env,
            input=input_data, stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None, check=False,
        )
    except OSError as error:
        raise BuildError(f"could not run {rendered[0]}: {error}") from error
    if result.returncode:
        detail = ""
        if capture:
            detail = (result.stderr or result.stdout or b"").decode(
                "utf-8", errors="replace").strip()
        suffix = f": {detail}" if detail else ""
        raise BuildError(f"{' '.join(rendered[:4])} failed ({result.returncode}){suffix}")
    return result.stdout or b""


def git_output(source: Path, *arguments: str) -> str:
    return run_command(["git", "-C", source, *arguments]).decode("utf-8").strip()


def verify_source(source: Path, *, expected_commit: str = SOURCE_COMMIT) -> dict[str, Any]:
    source = Path(source).resolve(strict=True)
    if not source.is_dir():
        raise BuildError(f"iDroidmony source is not a directory: {source}")
    actual = git_output(source, "rev-parse", "HEAD")
    if actual != expected_commit:
        raise BuildError(
            f"iDroidmony source must be at {expected_commit}; got {actual}"
        )
    dirty = git_output(
        source, "status", "--porcelain", "--untracked-files=no", "--", "ios/guest"
    )
    if dirty:
        raise BuildError("iDroidmony ios/guest has tracked modifications")
    records: dict[str, str] = {}
    for relative, expected_hash in (
        (PATCH_RELATIVE, PATCH_SHA256),
        (CONFIG_RELATIVE, CONFIG_SHA256),
        (SLOW_RELATIVE, SLOW_SHA256),
    ):
        path = source / relative
        if not path.is_file() or path.is_symlink():
            raise BuildError(f"missing pinned iDroidmony guest file: {relative.as_posix()}")
        actual_hash = sha256_bytes(canonical_text_bytes(path.read_bytes()))
        if actual_hash != expected_hash:
            raise BuildError(
                f"pinned iDroidmony guest file hash mismatch: {relative.as_posix()}"
            )
        records[relative.as_posix()] = actual_hash
    return {"commit": actual, "files": records}


def ensure_tarball(archive: Path, *, opener: Callable[..., Any] | None = None,
                   attempts: int = 3) -> str:
    archive = Path(archive)
    if archive.exists():
        if not archive.is_file() or archive.is_symlink():
            raise BuildError(f"kernel tarball is not a regular file: {archive}")
        actual = sha256_file(archive)
        if actual != KERNEL_SHA256:
            raise BuildError(
                f"Linux {KERNEL_VERSION} tarball SHA-256 mismatch: {actual}"
            )
        return actual
    archive.parent.mkdir(parents=True, exist_ok=True)
    partial = archive.with_name(f"{archive.name}.partial")
    open_url = opener or urllib.request.urlopen
    last_error: Exception | None = None
    for _ in range(max(1, attempts)):
        try:
            with open_url(KERNEL_URL, timeout=120) as response, partial.open("wb") as output:
                shutil.copyfileobj(response, output)
            actual = sha256_file(partial)
            if actual != KERNEL_SHA256:
                raise BuildError(
                    f"downloaded Linux {KERNEL_VERSION} tarball SHA-256 mismatch: {actual}"
                )
            os.replace(partial, archive)
            return actual
        except (OSError, urllib.error.URLError, BuildError) as error:
            last_error = error
            partial.unlink(missing_ok=True)
    raise BuildError(f"could not download pinned Linux {KERNEL_VERSION} tarball: {last_error}")


def patch_targets(patch_bytes: bytes) -> set[str]:
    targets: set[str] = set()
    try:
        text = patch_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BuildError("kernel.patch is not UTF-8") from error
    for line in text.splitlines():
        if not line.startswith(("--- ", "+++ ")):
            continue
        raw = line[4:].split("\t", 1)[0].strip()
        if raw == "/dev/null":
            continue
        if raw.startswith(("a/", "b/")):
            raw = raw[2:]
        path = PurePosixPath(raw)
        if path.is_absolute() or ".." in path.parts or "\\" in raw:
            raise BuildError(f"unsafe path in kernel.patch: {raw}")
        targets.add(path.as_posix())
    if not targets:
        raise BuildError("kernel.patch has no file targets")
    return targets


def validate_patch(patch_bytes: bytes) -> set[str]:
    patch_bytes = canonical_text_bytes(patch_bytes)
    if sha256_bytes(patch_bytes) != PATCH_SHA256:
        raise BuildError("kernel.patch does not match the pinned iDroidmony revision")
    targets = patch_targets(patch_bytes)
    if targets != PATCH_CHANGED_FILES:
        raise BuildError(
            f"kernel.patch targets changed: {sorted(targets ^ PATCH_CHANGED_FILES)}"
        )
    return targets


def extract_tarball(archive: Path, destination: Path) -> None:
    destination = Path(destination)
    if destination.exists():
        if not destination.is_dir() or any(destination.iterdir()):
            raise BuildError(f"kernel extraction directory is not empty: {destination}")
    else:
        destination.mkdir(parents=True)
    run_command([
        "tar", "-xf", archive, "-C", destination, "--strip-components=1",
    ], capture=False)
    for required in (
        "Makefile", "arch/arm64/Makefile", "kernel/time/Makefile",
        "kernel/time/sched_clock.c",
    ):
        if not (destination / required).is_file():
            raise BuildError(f"Linux tarball did not contain {required}")


def apply_kernel_patch(tree: Path, patch_bytes: bytes) -> None:
    patch_bytes = canonical_text_bytes(patch_bytes)
    validate_patch(patch_bytes)
    tree = Path(tree)
    run_command(
        ["patch", "-s", "-p1", "-d", tree, "--dry-run"],
        input_data=patch_bytes,
    )
    run_command(["patch", "-s", "-p1", "-d", tree], input_data=patch_bytes)
    tlbflush = tree / "arch/arm64/include/asm/tlbflush.h"
    context = tree / "arch/arm64/mm/context.c"
    if b"__tlb_only_here" not in tlbflush.read_bytes() or \
            b"tlb_keeps" not in context.read_bytes():
        raise BuildError("kernel.patch did not apply its expected arm64 TLB changes")


def prepare_fragment(config_bytes: bytes) -> bytes:
    config_bytes = canonical_text_bytes(config_bytes)
    if sha256_bytes(config_bytes) != CONFIG_SHA256:
        raise BuildError("kernel.config does not match the pinned iDroidmony revision")
    try:
        text = config_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise BuildError("kernel.config is not UTF-8") from error
    kept: list[str] = []
    for line in text.splitlines():
        if line.startswith("CONFIG_CROSS_MEMORY_ATTACH=") or \
                line.startswith("# CONFIG_CROSS_MEMORY_ATTACH is not set"):
            continue
        kept.append(line)
    kept.append("CONFIG_CROSS_MEMORY_ATTACH=y")
    return ("\n".join(kept) + "\n").encode("utf-8")


def install_slow_clock(tree: Path, slow_bytes: bytes) -> None:
    slow_bytes = canonical_text_bytes(slow_bytes)
    if sha256_bytes(slow_bytes) != SLOW_SHA256:
        raise BuildError("slow.c does not match the pinned iDroidmony revision")
    time_dir = Path(tree) / "kernel/time"
    if not time_dir.is_dir():
        raise BuildError(f"Linux tree has no kernel/time directory: {tree}")
    (time_dir / "slow.c").write_bytes(slow_bytes)
    makefile = time_dir / "Makefile"
    make_text = makefile.read_text(encoding="utf-8")
    lines = make_text.splitlines()
    if "obj-y += slow.o" not in lines:
        if make_text and not make_text.endswith("\n"):
            make_text += "\n"
        make_text += "obj-y += slow.o\n"
        makefile.write_text(make_text, encoding="utf-8", newline="\n")
    sched_clock = time_dir / "sched_clock.c"
    clock_text = sched_clock.read_text(encoding="utf-8")
    old = "void __init\nsched_clock_register"
    new = "void\nsched_clock_register"
    if old in clock_text:
        clock_text = clock_text.replace(old, new)
        sched_clock.write_text(clock_text, encoding="utf-8", newline="\n")
    elif new not in clock_text:
        raise BuildError("kernel/time/sched_clock.c has no expected sched_clock_register signature")


def install_macos_sorttable_compat(tree: Path) -> None:
    makefile = Path(tree) / SORTTABLE_MAKEFILE
    try:
        make_text = makefile.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise BuildError(f"could not read Linux host-tool makefile: {makefile}") from error
    lines = make_text.splitlines()
    expected = f"{SORTTABLE_FLAGS_LINE} {SORTTABLE_COMPAT_FLAG}"
    matches = [
        index for index, line in enumerate(lines)
        if line == SORTTABLE_FLAGS_LINE or line.startswith(f"{SORTTABLE_FLAGS_LINE} ")
    ]
    if len(matches) != 1:
        raise BuildError(
            f"{SORTTABLE_MAKEFILE} has no unique sorttable host-flags assignment"
        )
    index = matches[0]
    if lines[index] == expected:
        return
    if lines[index] != SORTTABLE_FLAGS_LINE:
        raise BuildError(
            f"{SORTTABLE_MAKEFILE} has an unexpected sorttable host-flags assignment"
        )
    lines[index] = expected
    ending = "\n" if make_text.endswith("\n") else ""
    makefile.write_text("\n".join(lines) + ending, encoding="utf-8", newline="\n")


def install_macos_modpost_compat(tree: Path) -> None:
    source = Path(tree) / MODPOST_FILE2ALIAS
    try:
        text = source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise BuildError(f"could not read Linux modpost source: {source}") from error
    patched_typedef = MODPOST_UUID_RENAMED_TYPEDEF
    patched_include = (
        f"{MODPOST_UUID_MACRO}{MODPOST_DEVICETABLE_INCLUDE}\n{MODPOST_UUID_UNDEF}"
    )
    if text.count(patched_typedef) == 1 and text.count(patched_include) == 1:
        return
    if text.count(MODPOST_UUID_TYPEDEF) != 1 or \
            text.count(MODPOST_DEVICETABLE_INCLUDE) != 1:
        raise BuildError(
            f"{MODPOST_FILE2ALIAS} has no unique Darwin uuid_t compatibility site"
        )
    text = text.replace(
        MODPOST_UUID_TYPEDEF, patched_typedef, 1
    ).replace(
        MODPOST_DEVICETABLE_INCLUDE, patched_include, 1
    )
    source.write_text(text, encoding="utf-8", newline="\n")


def parse_kernel_config(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("# CONFIG_") and line.endswith(" is not set"):
            values[line[2:-len(" is not set")]] = "n"
            continue
        match = re.fullmatch(r"(CONFIG_[A-Za-z0-9_]+)=(.*)", line)
        if match:
            values[match.group(1)] = match.group(2)
    return values


def validate_effective_config(config_bytes: bytes, fragment_bytes: bytes) -> dict[str, str]:
    values = parse_kernel_config(config_bytes.decode("utf-8"))
    required = {key: values.get(key) for key in REQUIRED_CONFIG}
    missing = {key: value for key, value in required.items()
               if value != REQUIRED_CONFIG[key]}
    if missing:
        raise BuildError(f"kernel .config is missing required iDroid options: {missing}")
    for key, expected in FORCED_CONFIG.items():
        if values.get(key) != expected:
            raise BuildError(f"kernel .config did not keep {key}={expected}")
    for line in fragment_bytes.decode("utf-8").splitlines():
        line = line.strip()
        if line.startswith("# CONFIG_") and line.endswith(" is not set"):
            key = line[2:-len(" is not set")]
            if values.get(key) == "y":
                raise BuildError(f"kernel .config unexpectedly enabled {key}=y")
            continue
        if not line.startswith("CONFIG_"):
            continue
        key, _, expected = line.partition("=")
        if not key or not expected:
            continue
        actual = values.get(key)
        if expected == "y" and actual != "y":
            raise BuildError(f"kernel .config lost fragment option {key}=y")
    return required


def build_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment.pop("KCONFIG_ALLCONFIG", None)
    environment.update({
        "ARCH": "arm64",
        "LLVM": "1",
        "KBUILD_BUILD_USER": "droidmony",
        "KBUILD_BUILD_HOST": "github",
        "KBUILD_BUILD_TIMESTAMP": "@0",
    })
    return environment


def config_command(make: str = "make") -> list[str]:
    if not make:
        raise BuildError("GNU Make executable must not be empty")
    return [make, "-s", "allnoconfig"]


def image_command(jobs: int = DEFAULT_JOBS, make: str = "make") -> list[str]:
    if not 1 <= jobs <= 256:
        raise BuildError("jobs must be between 1 and 256")
    if not make:
        raise BuildError("GNU Make executable must not be empty")
    return [make, "-s", f"-j{jobs}", "Image"]


def ensure_macos(platform_name: str | None = None) -> str:
    actual = platform.system() if platform_name is None else platform_name
    if actual != "Darwin":
        raise BuildError("the iDroidmony guest kernel must be built on macOS/Xcode")
    return "macOS"


def validate_arm64_image(data: bytes) -> dict[str, int | str]:
    if len(data) < ARM64_IMAGE_HEADER_BYTES:
        raise BuildError("kernel Image is shorter than the arm64 header")
    if len(data) < MIN_IMAGE_BYTES or len(data) > MAX_IMAGE_BYTES:
        raise BuildError(f"kernel Image size is outside the accepted bounds: {len(data)}")
    magic = struct.unpack_from("<I", data, 56)[0]
    if magic != ARM64_IMAGE_MAGIC:
        raise BuildError(f"kernel Image has wrong arm64 magic: 0x{magic:08x}")
    header_size = struct.unpack_from("<Q", data, 16)[0]
    if not MIN_IMAGE_BYTES <= header_size <= MAX_IMAGE_BYTES:
        raise BuildError(f"kernel Image header size is implausible: {header_size}")
    return {
        "size_bytes": len(data),
        "sha256": sha256_bytes(data),
        "magic": f"0x{magic:08x}",
        "header_image_size_bytes": header_size,
    }


def source_stamp(source: dict[str, Any], tarball_sha256: str) -> dict[str, Any]:
    return {
        "schema": 3,
        "source_commit": source["commit"],
        "kernel_version": KERNEL_VERSION,
        "tarball_sha256": tarball_sha256,
        "kernel_patch_sha256": source["files"][PATCH_RELATIVE.as_posix()],
        "kernel_config_sha256": source["files"][CONFIG_RELATIVE.as_posix()],
        "slow_c_sha256": source["files"][SLOW_RELATIVE.as_posix()],
        "macos_sorttable_compat": SORTTABLE_COMPAT_FLAG,
        "macos_modpost_uuid_compat": "uuid_t -> modpost_uuid_t",
    }


def prepare_source_tree(tree: Path, source: Path, archive: Path,
                        stamp: dict[str, Any]) -> Path:
    tree = Path(tree)
    if tree.exists():
        stamp_path = tree / STAMP_NAME
        try:
            recorded = json.loads(stamp_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise BuildError(
                f"incomplete kernel tree in {tree}; use a fresh --work"
            ) from error
        if recorded != stamp:
            raise BuildError(
                f"kernel tree in {tree} does not match this build; use a fresh --work"
            )
        return tree
    temporary = Path(tempfile.mkdtemp(prefix=f".linux-{KERNEL_VERSION}-", dir=tree.parent))
    try:
        extract_tarball(archive, temporary)
        patch_bytes = (source / PATCH_RELATIVE).read_bytes()
        config_bytes = (source / CONFIG_RELATIVE).read_bytes()
        slow_bytes = (source / SLOW_RELATIVE).read_bytes()
        apply_kernel_patch(temporary, patch_bytes)
        fragment = prepare_fragment(config_bytes)
        (temporary / "fragment").write_bytes(fragment)
        install_slow_clock(temporary, slow_bytes)
        install_macos_sorttable_compat(temporary)
        install_macos_modpost_compat(temporary)
        (temporary / STAMP_NAME).write_text(
            json.dumps(stamp, indent=2, sort_keys=True) + "\n",
            encoding="utf-8", newline="\n",
        )
        os.replace(temporary, tree)
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise
    return tree


def build(source: Path, work: Path, output: Path, receipt: Path, *,
          jobs: int = DEFAULT_JOBS, make: str = "make",
          platform_name: str | None = None) -> dict[str, Any]:
    ensure_macos(platform_name)
    if not 1 <= jobs <= 256:
        raise BuildError("jobs must be between 1 and 256")
    if not make:
        raise BuildError("GNU Make executable must not be empty")
    source = Path(source).resolve(strict=True)
    work = Path(work).resolve()
    work.mkdir(parents=True, exist_ok=True)
    output = Path(output).resolve()
    receipt = Path(receipt).resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    receipt.parent.mkdir(parents=True, exist_ok=True)
    source_info = verify_source(source)
    archive = work / KERNEL_TARBALL
    tarball_sha = ensure_tarball(archive)
    stamp = source_stamp(source_info, tarball_sha)
    tree = prepare_source_tree(work / f"linux-{KERNEL_VERSION}", source, archive, stamp)
    fragment = (tree / "fragment").read_bytes()
    environment = build_environment()
    config_environment = environment.copy()
    config_environment["KCONFIG_ALLCONFIG"] = str(tree / "fragment")
    run_command(config_command(make), cwd=tree, env=config_environment, capture=False)
    config_bytes = (tree / ".config").read_bytes()
    required = validate_effective_config(config_bytes, fragment)
    run_command(image_command(jobs, make), cwd=tree, env=environment, capture=False)
    image_path = tree / "arch/arm64/boot/Image"
    if not image_path.is_file() or image_path.is_symlink():
        raise BuildError("kernel build did not produce arch/arm64/boot/Image")
    data = image_path.read_bytes()
    image = validate_arm64_image(data)
    temporary_output = output.with_name(f".{output.name}.tmp-{os.getpid()}")
    try:
        temporary_output.write_bytes(data)
        os.replace(temporary_output, output)
    finally:
        temporary_output.unlink(missing_ok=True)
    report: dict[str, Any] = {
        "schema": 1,
        "scope": "pinned iDroidmony Linux 6.12.123 arm64 raw Image; built on macOS, guest not executed",
        "source_repository": SOURCE_REPOSITORY,
        "source_commit": source_info["commit"],
        "source_files": source_info["files"],
        "linux": {
            "version": KERNEL_VERSION,
            "tarball": KERNEL_TARBALL,
            "url": KERNEL_URL,
            "sha256": tarball_sha,
            "bytes": archive.stat().st_size,
        },
        "kernel_patch": {
            "path": PATCH_RELATIVE.as_posix(),
            "sha256": PATCH_SHA256,
            "changed_files": sorted(PATCH_CHANGED_FILES),
        },
        "kernel_config": {
            "path": CONFIG_RELATIVE.as_posix(),
            "sha256": CONFIG_SHA256,
            "fragment_sha256": sha256_bytes(fragment),
            "effective_sha256": sha256_bytes(config_bytes),
            "forced": dict(FORCED_CONFIG),
            "required": required,
        },
        "slow_clock": {
            "path": SLOW_RELATIVE.as_posix(),
            "sha256": SLOW_SHA256,
            "installed": "kernel/time/slow.c",
            "makefile_entry": "obj-y += slow.o",
            "sched_clock_edit": "void __init\\nsched_clock_register -> void\\nsched_clock_register",
        },
        "macos_host_tool_compat": {
            "makefile": SORTTABLE_MAKEFILE,
            "target": "scripts/sorttable",
            "makefile_entry": f"{SORTTABLE_FLAGS_LINE} {SORTTABLE_COMPAT_FLAG}",
            "reason": "Darwin libelf uses unsigned long for 64-bit ELF fields while Linux uses uint64_t",
            "modpost_source": MODPOST_FILE2ALIAS,
            "modpost_uuid_edit": "rename local uuid_t to modpost_uuid_t around mod_devicetable.h",
        },
        "build": {
            "platform": "macOS",
            "runner": "xcode-27",
            "arch": "arm64",
            "llvm": "1",
            "jobs": jobs,
            "commands": [config_command(make), image_command(jobs, make)],
            "environment": {
                "ARCH": "arm64",
                "LLVM": "1",
                "KBUILD_BUILD_USER": "droidmony",
                "KBUILD_BUILD_HOST": "github",
                "KBUILD_BUILD_TIMESTAMP": "@0",
            },
        },
        "image": {
            "name": output.name,
            **image,
        },
        "kernel_built": True,
        "guest_executed": False,
        "guest_execution_proven": False,
        "android_runtime_built": False,
    }
    serialized = json.dumps(report, indent=2, sort_keys=True) + "\n"
    temporary_receipt = receipt.with_name(f".{receipt.name}.tmp-{os.getpid()}")
    try:
        temporary_receipt.write_text(serialized, encoding="utf-8", newline="\n")
        os.replace(temporary_receipt, receipt)
    finally:
        temporary_receipt.unlink(missing_ok=True)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path,
                        help=f"iDroidmony checkout at {SOURCE_COMMIT}")
    parser.add_argument("--work", required=True, type=Path,
                        help="cache/build directory for the tarball and Linux tree")
    parser.add_argument("--output", required=True, type=Path,
                        help="output raw arm64 Linux Image path")
    parser.add_argument("--receipt", required=True, type=Path,
                        help="deterministic JSON build receipt path")
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS,
                        help=f"parallel make jobs (default {DEFAULT_JOBS})")
    parser.add_argument("--make", default="make",
                        help="GNU Make >= 4.0 executable (macOS Homebrew: gmake)")
    args = parser.parse_args(argv)
    try:
        report = build(
            args.source, args.work, args.output, args.receipt,
            jobs=args.jobs, make=args.make,
        )
    except (BuildError, OSError, ValueError, subprocess.SubprocessError,
            tarfile.TarError, urllib.error.URLError) as error:
        parser.exit(1, f"iDroidmony guest kernel build failed: {error}\n")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
