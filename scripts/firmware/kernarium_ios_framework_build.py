#!/usr/bin/env python3
"""Build and package the pinned image-boot-only Kernarium iOS device runtime.

The builder produces one complete iOS device slice:

  <output-dir>/ios-arm64/
    KRuntime_6_18_4K.framework
    MesaEGL.framework
    MesaGallium.framework
    KosmicKrisp.framework
    dSYMs/
      KRuntime_6_18_4K.framework.dSYM
      MesaEGL.framework.dSYM
      MesaGallium.framework.dSYM
      KosmicKrisp.framework.dSYM

The runtime is built from a clean pinned Kernarium checkout in an isolated Git
worktree with scripts/firmware/kernarium-ios-image-boot-only.patch. The build
skips Android and guest firmware signature verification, matching iDroid. No
guest is launched and no boot or execution proof is claimed.
"""

from __future__ import annotations

import argparse
import ast
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from typing import Any, Iterator


ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))
KERNARIUM_LOCK = LOCK["ios_userspace"]["kernarium"]
SOURCE_REPOSITORY = str(KERNARIUM_LOCK["repository"])
SOURCE_COMMIT = str(KERNARIUM_LOCK["commit"])
EXPECTED_SOURCE_COMMIT = "68f954512524ad797966eaffb8b9eb6517384f74"
PATCH = ROOT / "scripts/firmware/kernarium-ios-image-boot-only.patch"
PATCH_SHA256 = "2ba7a762f11bddb6808022ebd89ba0a9308fd698e628071dd12d6e7f54168d28"
PATCH_CHANGED_FILES = {
    "dependencies/build-apple-gpu.sh",
    "Kernarium/Runtime/CMakeLists.txt",
    "Kernarium/Runtime/KernariumImageBoot.hpp",
    "Kernarium/Runtime/KernariumRuntime.mm",
    "kernel/common/artifacts/kernel_artifact.py",
}

RUNTIME_FRAMEWORK = "KRuntime_6_18_4K"
EXPECTED_RUNTIME_INSTALL_NAME = (
    "@rpath/KRuntime_6_18_4K.framework/KRuntime_6_18_4K"
)
GPU_FRAMEWORKS = ("MesaEGL", "MesaGallium", "KosmicKrisp")
PACKAGED_FRAMEWORKS = (RUNTIME_FRAMEWORK, *GPU_FRAMEWORKS)
GPU_BUNDLE_IDENTIFIERS = {
    "MesaEGL": "org.linux-um-darwin.mesa.EGL",
    "MesaGallium": "org.linux-um-darwin.mesa.Gallium",
    "KosmicKrisp": "org.linux-um-darwin.KosmicKrisp",
}
REQUIRED_RUNTIME_EXPORTS = (
    "_kernarium_runtime_get_api_v28",
    "_kernarium_runtime_image_boot_only",
)
REQUIRED_RUNTIME_DEPENDENCIES = (
    "@rpath/MesaEGL.framework/MesaEGL",
    "@rpath/MesaGallium.framework/MesaGallium",
    "@rpath/KosmicKrisp.framework/KosmicKrisp",
)
FORBIDDEN_RUNTIME_SECTIONS = (
    ("__TEXT", "__uml_boot_base"),
    ("__TEXT", "__uml_boot_init"),
)
KERNEL_SECTION = ("__TEXT", "__uml_elf")
KERNEL_DESCRIPTOR_REL = "kernel/mainline-6.18/artifacts/accepted-4k.env"
KERNEL_RELEASE_ID = "20261213-k61867r2-linux-arm64"
KERNEL_DIRECTORY_NAME = "mainline-6.18-arm64-4k-20261213-k61867r2-linux-arm64"
KERNEL_FAMILY = "mainline-6.18"
KERNEL_SLICE = "arm64"
KERNEL_RELEASE_SERIES = "6.18.67"
KERNEL_PAGE_SIZE = 4096
KERNEL_VOLUME_GIB = 32
EXPECTED_KERNEL_DESCRIPTOR = {
    "UML_KERNEL_ARTIFACT_SCHEMA": "3",
    "UML_KERNEL_ARTIFACT_RELEASE_ID": KERNEL_RELEASE_ID,
    "UML_KERNEL_ARTIFACT_DIRECTORY_NAME": KERNEL_DIRECTORY_NAME,
    "UML_KERNEL_ARTIFACT_FAMILY": KERNEL_FAMILY,
    "UML_KERNEL_ARTIFACT_SLICE": KERNEL_SLICE,
    "UML_KERNEL_ARTIFACT_RELEASE": "6.18.67-gc7cdb70f3102",
    "UML_KERNEL_ARTIFACT_PAGE_SIZE": str(KERNEL_PAGE_SIZE),
    "UML_KERNEL_ARTIFACT_FINAL_TREE": "726c04beda7431546f3c2210c1a6c351e7fc1747",
    "UML_KERNEL_ARTIFACT_ABI_VERSION": "30",
    "UML_KERNEL_ARTIFACT_ABI_FINGERPRINT": "0xaa85df28ff16d6b5",
}

STAGES = ("host-tools", "gpu", "network", "kernel", "framework")
DEFAULT_JOBS = 8
DEFAULT_MIN_FREE_GIB = 64.0
PYTHON = sys.executable or "python3"
API_DEFINE = re.compile(
    rb"^#define KERNARIUM_RUNTIME_API_VERSION ([0-9]+)U\r?$", re.MULTILINE
)
API_STAMP = re.compile(rb"kernarium-runtime-api-version=([0-9]+)U\x00")
DOTTED_VERSION = re.compile(r"^\d+(?:\.\d+){0,2}$")

CPU_TYPE_ARM64 = 0x0100000C
MH_DYLIB = 6
MH_DSYM = 0x0A
LC_SYMTAB = 0x02
LC_LOAD_DYLIB = 0x0C
LC_ID_DYLIB = 0x0D
LC_LOAD_WEAK_DYLIB = 0x80000018
LC_REEXPORT_DYLIB = 0x8000001F
LC_LAZY_LOAD_DYLIB = 0x20
LC_LOAD_UPWARD_DYLIB = 0x80000023
LC_SEGMENT_64 = 0x19
LC_RPATH = 0x8000001C
LC_CODE_SIGNATURE = 0x1D
LC_UUID = 0x1B
LC_BUILD_VERSION = 0x32
DYLIB_COMMANDS = {
    LC_LOAD_DYLIB,
    LC_LOAD_WEAK_DYLIB,
    LC_REEXPORT_DYLIB,
    LC_LAZY_LOAD_DYLIB,
    LC_LOAD_UPWARD_DYLIB,
}
ZEROFILL_SECTION_TYPES = {0x1, 0xC, 0x12}

FORBIDDEN_HOST_MARKERS = (
    b"FEXMemJIT",
    b"FEXMem_CPUBackend",
    b"JITMEAS ",
    b"DARWIN_UML_AOT_REPORT",
    b"6memory23audit_executable_counts",
    b"UML_MEMORY_COUNT_AUDIT_BUILD",
    b"KERNARIUM_BOOT_PAYLOAD",
    b"KERNARIUM_ANDROID_ADB_AUTH",
    b"KERNARIUM_AUDIO_OUTPUT",
    b"KRuntime_Android_",
    b"KRuntime_X86_64_",
    b"UmlArm64Aot",
)
FORBIDDEN_EXPORT_PATTERNS = (
    re.compile(r"^_(?:uml_x86_64_|_ZN3uml3cpu6x86_64|ZN7FEXCore|softfloat_|extF80_|f128_)$"
               r"|^_(?:uml_x86_64_|_ZN3uml3cpu6x86_64|ZN7FEXCore|softfloat_|extF80_|f128_)"),
    re.compile(r"^_(?:FexEngine|FEXMemJIT|FEXMem_CPUBackend)"),
    re.compile(r"(?i)(?:UmlArm64Aot|KRuntime_Android_|KRuntime_X86_64_|kernarium_runtime_android"
               r"|android_runtime)"),
)
FORBIDDEN_DEPENDENCY_MARKERS = (
    "Lavapipe",
    "UmlArm64Aot",
    "FEXCore",
    "KRuntime_Android_",
    "KRuntime_X86_64_",
)


class BuildError(RuntimeError):
    pass


def run_command(
    args: list[str | Path],
    *,
    cwd: Path | None = None,
    capture: bool = False,
    env: dict[str, str] | None = None,
    accept: tuple[int, ...] = (0,),
) -> tuple[int, str]:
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
    if result.returncode not in accept:
        output = (result.stdout or "")[-8000:] if capture else ""
        raise BuildError(
            f"Command failed ({result.returncode}): {' '.join(rendered[:5])}\n{output}"
        )
    return result.returncode, result.stdout or ""


def command(
    args: list[str | Path],
    *,
    cwd: Path | None = None,
    capture: bool = False,
    env: dict[str, str] | None = None,
) -> str:
    return run_command(args, cwd=cwd, capture=capture, env=env)[1]


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_json_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        prefix=f".{path.name}.",
        dir=path.parent,
        delete=False,
        newline="\n",
    ) as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, indent=2)
        stream.write("\n")
    try:
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def absolute_path(path: Path) -> Path:
    expanded = path.expanduser()
    if expanded.is_symlink():
        return Path(os.path.abspath(expanded))
    return expanded.resolve(strict=False)


def signature_policy_report() -> dict[str, Any]:
    guest = LOCK["ios_userspace"]["guest"]
    if (
        guest.get("guest_signature_verification") is not False
        or guest.get("apple_boot_authorization_required") is not False
        or guest.get("signature_policy") != "skipped-idroid-parity"
    ):
        raise BuildError("Kernarium must retain the iDroid metadata-only signature policy")
    return {
        "guest_signature_verification": False,
        "apple_boot_authorization_required": False,
        "signature_policy": "skipped-idroid-parity",
        "guest_execution_proven": False,
    }


def verify_patch() -> str:
    if not PATCH.is_file():
        raise BuildError(f"missing reviewed image-boot-only patch: {PATCH}")
    data = PATCH.read_bytes()
    digest = sha256_bytes(data)
    if digest != PATCH_SHA256:
        raise BuildError(
            f"image-boot-only patch checksum mismatch: expected {PATCH_SHA256}, got {digest}"
        )
    text = data.decode("utf-8")
    changed = [
        line.split(" b/", 1)[1]
        for line in text.splitlines()
        if line.startswith("diff --git a/")
    ]
    if len(changed) != len(PATCH_CHANGED_FILES) or set(changed) != PATCH_CHANGED_FILES:
        raise BuildError("image-boot-only patch does not touch exactly the reviewed runtime files")
    for token in (
        "UML_KERNARIUM_IMAGE_BOOT_ONLY",
        "KERNARIUM_RUNTIME_IMAGE_BOOT_ONLY",
        "kernarium_runtime_image_boot_only",
        "$(dirname -- \"$BISON\"):$(dirname -- \"$FLEX\")",
        'if key == "UML_KERNEL_ARTIFACT_RELEASE":',
        "-#if !KERNARIUM_RUNTIME_ANDROID_GUEST\n"
        "+#if !KERNARIUM_RUNTIME_ANDROID_GUEST && !KERNARIUM_RUNTIME_IMAGE_BOOT_ONLY\n"
        " std::string fbconFontArgument",
    ):
        if token not in text:
            raise BuildError(f"image-boot-only patch is missing reviewed symbol: {token}")
    return digest


def parse_env_file(path: Path) -> dict[str, str]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise BuildError(f"cannot read environment descriptor {path}: {error}") from error
    values: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, separator, raw = stripped.partition("=")
        if not separator or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
            raise BuildError(f"invalid descriptor line in {path}: {line!r}")
        if key in values:
            raise BuildError(f"duplicate descriptor key in {path}: {key}")
        value = raw.strip()
        if value.startswith(("'", '"')):
            try:
                parsed = ast.literal_eval(value)
            except (SyntaxError, ValueError) as error:
                raise BuildError(f"invalid quoted descriptor value for {key} in {path}") from error
            if not isinstance(parsed, str):
                raise BuildError(f"descriptor value for {key} in {path} is not a string")
            value = parsed
        values[key] = value
    return values


def load_kernel_descriptor(source: Path) -> dict[str, str]:
    path = source / KERNEL_DESCRIPTOR_REL
    descriptor = parse_env_file(path)
    if descriptor != EXPECTED_KERNEL_DESCRIPTOR:
        missing = sorted(set(EXPECTED_KERNEL_DESCRIPTOR) - set(descriptor))
        extra = sorted(set(descriptor) - set(EXPECTED_KERNEL_DESCRIPTOR))
        changed = sorted(
            key
            for key, value in EXPECTED_KERNEL_DESCRIPTOR.items()
            if descriptor.get(key) != value
        )
        raise BuildError(
            f"accepted kernel descriptor differs from the reviewed pin "
            f"(missing={missing}, extra={extra}, changed={changed})"
        )
    return descriptor


def verify_source(source: Path) -> str:
    try:
        source = source.expanduser().resolve(strict=True)
    except OSError as error:
        raise BuildError(f"Kernarium source is unavailable: {source}: {error}") from error
    if not source.is_dir():
        raise BuildError(f"Kernarium source is not a directory: {source}")
    required = (
        "CMakePresets.json",
        "Kernarium/Runtime/CMakeLists.txt",
        "Kernarium/Runtime/KernariumRuntime.mm",
        "Kernarium/PrivacyManifests/KRuntime.xcprivacy",
        "dependencies/prepare.sh",
        "dependencies/publish-prefix.py",
        "dependencies/build-kernel-host-tools.sh",
        "dependencies/build-apple-gpu.sh",
        "dependencies/build-ios-network.sh",
        "kernel/mainline-6.18/scripts/prepare-source.sh",
        "kernel/mainline-6.18/scripts/source-location.sh",
        "kernel/mainline-6.18/build/build-kernel.sh",
        "kernel/mainline-6.18/build/publish-artifact.py",
        "kernel/common/artifacts/verify-kernel-artifact.py",
        "kernel/common/abi/identity.env",
        "scripts/check-runtime-api-version.py",
        "scripts/check-privacy-manifests.py",
        "scripts/check-no-fexcore.py",
        "scripts/check-no-x86-engine.py",
        "scripts/check-no-aot-diagnostics.py",
        "scripts/check-software-renderer.py",
        "scripts/check-host-name.py",
    )
    missing = [relative for relative in required if not (source / relative).is_file()]
    if missing:
        raise BuildError(f"Kernarium source is incomplete; missing: {', '.join(missing)}")
    commit = command(["git", "-C", source, "rev-parse", "HEAD"], capture=True).strip()
    if SOURCE_COMMIT != EXPECTED_SOURCE_COMMIT or KERNARIUM_LOCK.get("framework") != (
        RUNTIME_FRAMEWORK + ".framework"
    ):
        raise BuildError("firmware source lock no longer matches the reviewed Kernarium snapshot")
    if commit != SOURCE_COMMIT:
        raise BuildError(
            f"Kernarium source pin mismatch: expected {SOURCE_COMMIT}, got {commit}"
        )
    dirty = command(
        ["git", "-C", source, "status", "--porcelain", "--untracked-files=no"],
        capture=True,
    )
    if dirty.strip():
        raise BuildError("Kernarium source checkout has modified tracked files")
    return commit


def read_runtime_api_version(source: Path) -> int:
    header = source / "Kernarium/Runtime/KernariumRuntime.h"
    try:
        values = API_DEFINE.findall(header.read_bytes())
    except OSError as error:
        raise BuildError(f"cannot read runtime API header {header}: {error}") from error
    if len(values) != 1:
        raise BuildError(f"{header} has no single KERNARIUM_RUNTIME_API_VERSION definition")
    return int(values[0])


def validate_host() -> dict[str, str]:
    system = platform.system()
    machine = platform.machine().lower()
    if system != "Darwin" or machine not in ("arm64", "aarch64"):
        raise BuildError("Kernarium iOS framework build is restricted to an Apple Silicon macOS host")
    xcode = command(["xcodebuild", "-version"], capture=True)
    xcode_version = xcode.splitlines()[0].strip() if xcode.splitlines() else ""
    if not re.match(r"^Xcode 27\.", xcode_version):
        raise BuildError(f"Xcode 27 is required, got: {xcode_version or 'no output'}")
    iphone_sdk = command(
        ["xcrun", "--sdk", "iphoneos", "--show-sdk-version"], capture=True
    ).strip()
    mac_sdk = command(["xcrun", "--sdk", "macosx", "--show-sdk-version"], capture=True).strip()
    if not iphone_sdk.startswith("27."):
        raise BuildError(f"iPhoneOS 27 SDK is required, got: {iphone_sdk or 'no output'}")
    required = (
        "git",
        "cmake",
        "ninja",
        "meson",
        "pkg-config",
        "autoreconf",
        "bison",
        "flex",
        "m4",
        "rsync",
        "tar",
        "python3",
        "xcrun",
        "hdiutil",
        "diskutil",
        "newfs_apfs",
        "shasum",
        "ar",
        "lipo",
        "nm",
        "otool",
        "strip",
        "dsymutil",
        "codesign",
        "install_name_tool",
        "plutil",
    )
    missing = [tool for tool in required if shutil.which(tool) is None]
    make_tool = os.environ.get("UML_KERNEL_MAKE", "").strip() or "gmake"
    compiler_tool = os.environ.get("UML_KERNEL_CC", "").strip() or "clang"
    linker_tool = os.environ.get("UML_KERNEL_LD", "").strip() or "ld.lld"
    for tool in (make_tool, compiler_tool, linker_tool):
        if shutil.which(tool) is None:
            missing.append(tool)
    if missing:
        raise BuildError(f"required build tools are unavailable on PATH: {', '.join(missing)}")
    validate_kernel_compiler(compiler_tool)
    return {
        "system": "macOS",
        "architecture": "arm64",
        "xcode": xcode_version,
        "iphoneos_sdk": iphone_sdk,
        "macosx_sdk": mac_sdk,
    }


def validate_kernel_compiler(compiler: str) -> None:
    probe_source = """\
#define __counted_by(member) __attribute__((__counted_by__(member)))
struct uml_counted_by_probe { int count; int values[] __counted_by(count); };
int uml_counted_by_probe(struct uml_counted_by_probe *probe) {
  return __builtin_types_compatible_p(__typeof__(probe->values), __typeof__(&(probe->values)[0]));
}
"""
    with tempfile.TemporaryDirectory(prefix="kernarium-cc-probe.") as temporary:
        source = Path(temporary) / "counted_by.c"
        output = Path(temporary) / "counted_by.o"
        source.write_text(probe_source, encoding="utf-8", newline="\n")
        try:
            command(
                [compiler, "-x", "c", "-Werror", "-c", source, "-o", output],
                capture=True,
            )
        except BuildError as error:
            raise BuildError(
                "C compiler lacks Linux 6.18 __counted_by type-expression support: "
                f"{compiler} (install a newer LLVM or set UML_KERNEL_CC)"
            ) from error


def nearest_existing_parent(path: Path) -> Path:
    candidate = path.expanduser().resolve(strict=False)
    while not candidate.exists():
        if candidate.parent == candidate:
            raise BuildError(f"no existing parent for disk-space check: {path}")
        candidate = candidate.parent
    return candidate


def check_disk_space(path: Path, minimum_gib: float) -> dict[str, Any]:
    if minimum_gib < 0:
        raise BuildError("--min-free-gb must be non-negative")
    existing = nearest_existing_parent(path)
    usage = shutil.disk_usage(existing)
    required = int(minimum_gib * 1024 ** 3)
    if usage.free < required:
        raise BuildError(
            f"only {usage.free / 1024 ** 3:.1f} GiB free at {existing}; "
            f"at least {minimum_gib:.1f} GiB is required"
        )
    return {
        "checked_path": str(existing),
        "available_bytes": usage.free,
        "required_bytes": required,
    }


def check_output_paths(source: Path, work: Path, output_dir: Path, receipt: Path) -> None:
    for label, path in (("work", work), ("output directory", output_dir), ("receipt", receipt)):
        if is_within(path, source):
            raise BuildError(
                f"{label} must not be inside the pinned Kernarium source checkout: {path}"
            )


def base_environment(work: Path) -> dict[str, str]:
    environment = dict(os.environ)
    environment.update(
        {
            "UML_DEPENDENCY_SOURCE_ROOT": str(work / "dependencies/sources"),
            "UML_DEPENDENCY_CACHE": str(work / "dependencies/cache"),
            "UML_APPLE_GPU_DEPENDENCY_PREFIX": str(
                work / "dependencies/apple-gpu-ios-device-arm64"
            ),
            "UML_APPLE_GPU_DEPENDENCY_BUILD_ROOT": str(
                work / "dependencies/build/apple-gpu"
            ),
            "UML_IOS_NETWORK_DEPENDENCY_PREFIX": str(
                work / "dependencies/ios-network-ios-device-arm64"
            ),
            "UML_IOS_NETWORK_DEPENDENCY_BUILD_ROOT": str(
                work / "dependencies/build/ios-network"
            ),
            "UML_KERNEL_CACHE_DIR": str(work / "kernel/cache"),
            "UML_KERNEL_HOST_TOOLS_PREFIX": str(
                work / "dependencies/kernel-host-tools"
            ),
            "UML_KERNEL_HOST_TOOLS_BUILD_ROOT": str(
                work / "dependencies/build/kernel-host-tools"
            ),
        }
    )
    return environment


def require_positive_jobs(jobs: int) -> None:
    if jobs <= 0:
        raise BuildError("--jobs must be a positive integer")


def ensure_prefix_absent_or_directory(prefix: Path, label: str) -> bool:
    if prefix.is_symlink():
        raise BuildError(f"{label} prefix must not be a symlink: {prefix}")
    if prefix.exists():
        if not prefix.is_dir():
            raise BuildError(f"{label} prefix is not a directory: {prefix}")
        return True
    return False


def ensure_host_tools(
    source: Path,
    work: Path,
    jobs: int,
    environment: dict[str, str],
) -> dict[str, Any]:
    prefix = work / "dependencies/kernel-host-tools"
    sources = work / "dependencies/sources"
    cache = work / "dependencies/cache"
    script = source / "dependencies/build-kernel-host-tools.sh"
    environment = dict(environment)
    environment["UML_KERNEL_HOST_TOOLS_PREFIX"] = str(prefix)
    existing = ensure_prefix_absent_or_directory(prefix, "kernel host tools")
    if existing:
        command(
            [script, "--verify-only", "--output", prefix],
            env=environment,
            capture=True,
        )
        return {"prefix": str(prefix), "reused_existing": True}
    prepare = source / "dependencies/prepare.sh"
    command(
        [prepare, "--product", "kernel-host-tools", "--root", sources, "--cache", cache],
        env=environment,
    )
    command(
        [
            prepare,
            "--archive-manifest",
            source / "dependencies/kernel-host-tools/archives.tsv",
            "--cache",
            cache,
        ],
        env=environment,
    )
    command(
        [
            script,
            "--source-root",
            sources,
            "--cache",
            cache,
            "--output",
            prefix,
            "--work-root",
            work / "dependencies/build/kernel-host-tools",
            "--jobs",
            str(jobs),
        ],
        env=environment,
    )
    return {"prefix": str(prefix), "reused_existing": False}


def ensure_apple_gpu(
    source: Path,
    work: Path,
    jobs: int,
    environment: dict[str, str],
) -> dict[str, Any]:
    prefix = work / "dependencies/apple-gpu-ios-device-arm64"
    sources = work / "dependencies/sources"
    cache = work / "dependencies/cache"
    script = source / "dependencies/build-apple-gpu.sh"
    environment = dict(environment)
    environment["UML_APPLE_GPU_DEPENDENCY_PREFIX"] = str(prefix)
    existing = ensure_prefix_absent_or_directory(prefix, "Apple GPU")
    if existing:
        command(
            [script, "--platform", "ios", "--prefix", prefix, "--verify-only"],
            env=environment,
            capture=True,
        )
        return {"prefix": str(prefix), "reused_existing": True}
    prepare = source / "dependencies/prepare.sh"
    command(
        [
            prepare,
            "--product",
            "apple-gpu-vulkan-experiment",
            "--root",
            sources,
            "--cache",
            cache,
        ],
        env=environment,
    )
    command(
        [
            script,
            "--platform",
            "ios",
            "--source-root",
            sources,
            "--prefix",
            prefix,
            "--work-root",
            work / "dependencies/build/apple-gpu",
            "--jobs",
            str(jobs),
        ],
        env=environment,
    )
    return {"prefix": str(prefix), "reused_existing": False}


def ensure_ios_network(
    source: Path,
    work: Path,
    jobs: int,
    environment: dict[str, str],
) -> dict[str, Any]:
    prefix = work / "dependencies/ios-network-ios-device-arm64"
    sources = work / "dependencies/sources"
    cache = work / "dependencies/cache"
    script = source / "dependencies/build-ios-network.sh"
    environment = dict(environment)
    environment["UML_IOS_NETWORK_DEPENDENCY_PREFIX"] = str(prefix)
    existing = ensure_prefix_absent_or_directory(prefix, "iOS network")
    if existing:
        command(
            [script, "--platform", "ios", "--prefix", prefix, "--verify-only"],
            env=environment,
            capture=True,
        )
        return {"prefix": str(prefix), "reused_existing": True}
    prepare = source / "dependencies/prepare.sh"
    command(
        [
            prepare,
            "--product",
            "ios-network",
            "--root",
            sources,
            "--cache",
            cache,
        ],
        env=environment,
    )
    command(
        [
            script,
            "--platform",
            "ios",
            "--source-root",
            sources,
            "--prefix",
            prefix,
            "--work-root",
            work / "dependencies/build/ios-network",
            "--jobs",
            str(jobs),
        ],
        env=environment,
    )
    return {"prefix": str(prefix), "reused_existing": False}


@contextmanager
def patched_source(source: Path, work: Path) -> Iterator[tuple[Path, str]]:
    patch_sha = verify_patch()
    destination = work / "sources/kernarium-image-boot-only"
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        command(["git", "-C", source, "worktree", "remove", "--force", destination])
    command(
        [
            "git",
            "-C",
            source,
            "worktree",
            "add",
            "--detach",
            destination,
            SOURCE_COMMIT,
        ]
    )
    try:
        command(["git", "-C", destination, "apply", "--check", PATCH])
        command(["git", "-C", destination, "apply", PATCH])
        changed = command(
            ["git", "-C", destination, "diff", "--name-only"], capture=True
        ).splitlines()
        if set(changed) != PATCH_CHANGED_FILES or len(changed) != len(PATCH_CHANGED_FILES):
            raise BuildError(
                "image-boot-only patch changed files outside the reviewed runtime surface"
            )
        yield destination, patch_sha
    finally:
        if destination.exists():
            command(["git", "-C", source, "worktree", "remove", "--force", destination])


def resolve_llvm_objcopy(environment: dict[str, str]) -> Path:
    configured = environment.get("UML_KERNEL_OBJCOPY", "").strip()
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured))
    compiler = environment.get("UML_KERNEL_CC", "").strip() or "clang"
    compiler_path = shutil.which(compiler)
    if compiler_path:
        candidates.append(Path(compiler_path).resolve().parent / "llvm-objcopy")
    located = shutil.which("llvm-objcopy")
    if located:
        candidates.append(Path(located))
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.expanduser().resolve()
    status, output = run_command(
        ["xcrun", "--find", "llvm-objcopy"],
        capture=True,
        env=environment,
        accept=(0, 1),
    )
    if status == 0 and output.strip():
        candidate = Path(output.strip().splitlines()[-1])
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.resolve()
    raise BuildError(
        "llvm-objcopy is required to publish the kernel artifact; install LLVM or set UML_KERNEL_OBJCOPY"
    )


def verify_kernel_artifact(
    source: Path,
    candidate: Path,
    environment: dict[str, str],
) -> dict[str, Any]:
    load_kernel_descriptor(source)
    try:
        resolved = candidate.expanduser().resolve(strict=True)
    except OSError as error:
        raise BuildError(f"kernel artifact is unavailable: {candidate}: {error}") from error
    if resolved.name != KERNEL_DIRECTORY_NAME:
        nested = resolved / KERNEL_DIRECTORY_NAME
        if nested.is_dir():
            resolved = nested
        else:
            raise BuildError(
                f"kernel artifact must be {KERNEL_DIRECTORY_NAME}, got: {resolved}"
            )
    command(
        [
            PYTHON,
            "-B",
            source / "kernel/common/artifacts/verify-kernel-artifact.py",
            "--artifact",
            resolved,
            "--common-root",
            source / "kernel/common",
            "--abi-metadata",
            source / "kernel/common/abi/identity.env",
            "--compatible",
            "--expected-family",
            KERNEL_FAMILY,
            "--expected-slice",
            KERNEL_SLICE,
            "--expected-release-series",
            KERNEL_RELEASE_SERIES,
        ],
        env=environment,
    )
    manifest_path = resolved / "kernel-artifact.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise BuildError(f"cannot read verified kernel manifest {manifest_path}: {error}") from error
    release = manifest.get("release")
    release_matches = isinstance(release, str) and (
        release == KERNEL_RELEASE_SERIES
        or release.startswith(KERNEL_RELEASE_SERIES + "-")
        or release.startswith(KERNEL_RELEASE_SERIES + ".")
    )
    if (
        manifest.get("release_id") != KERNEL_RELEASE_ID
        or manifest.get("directory_name") != KERNEL_DIRECTORY_NAME
        or manifest.get("family") != KERNEL_FAMILY
        or manifest.get("slice") != KERNEL_SLICE
        or manifest.get("page_size") != KERNEL_PAGE_SIZE
        or not release_matches
        or manifest.get("source", {}).get("final_tree")
        != EXPECTED_KERNEL_DESCRIPTOR["UML_KERNEL_ARTIFACT_FINAL_TREE"]
    ):
        raise BuildError("verified kernel artifact manifest does not match the accepted descriptor")
    vmlinux = resolved / "kernel/vmlinux"
    return {
        "release_id": KERNEL_RELEASE_ID,
        "directory_name": KERNEL_DIRECTORY_NAME,
        "directory": str(resolved),
        "manifest": str(manifest_path),
        "manifest_sha256": sha256_file(manifest_path),
        "vmlinux": str(vmlinux),
        "vmlinux_sha256": sha256_file(vmlinux),
        "vmlinux_size_bytes": vmlinux.stat().st_size,
        "family": KERNEL_FAMILY,
        "slice": KERNEL_SLICE,
        "page_size": KERNEL_PAGE_SIZE,
        "release": release,
        "abi": manifest.get("abi"),
        "source_final_tree": manifest.get("source", {}).get("final_tree"),
    }


def resolve_xcode_tool(name: str) -> Path:
    tool = Path(
        command(
            ["xcrun", "--sdk", "macosx", "--find", name],
            capture=True,
        ).strip()
    )
    if not tool.is_absolute() or not tool.is_file():
        raise BuildError(f"xcrun did not report a valid Xcode {name} path: {tool}")
    return tool


def resolve_kernel_compiler(environment: dict[str, str]) -> Path:
    configured = environment.get("UML_KERNEL_CC", "").strip() or "clang"
    located = shutil.which(configured, path=environment.get("PATH"))
    return Path(located).resolve() if located else Path(configured)


def inherit_kernel_llvm_tools(
    environment: dict[str, str],
    compiler: Path,
) -> None:
    for variable, name in (
        ("UML_KERNEL_AR", "llvm-ar"),
        ("UML_KERNEL_NM", "llvm-nm"),
        ("UML_KERNEL_OBJCOPY", "llvm-objcopy"),
        ("UML_KERNEL_OBJDUMP", "llvm-objdump"),
        ("UML_KERNEL_READELF", "llvm-readelf"),
        ("UML_KERNEL_STRIP", "llvm-strip"),
    ):
        candidate = compiler.parent / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            environment.setdefault(variable, str(candidate))


def write_darwin_uml_compiler_wrapper(
    path: Path,
    kernel_compiler: Path,
    xcode_compiler: Path,
) -> Path:
    script = f"""#!/bin/sh
set -eu
kernel_compiler={shlex.quote(str(kernel_compiler))}
xcode_compiler={shlex.quote(str(xcode_compiler))}
chan_user_probe=0
console_input_probe=0
has_dependency_file=0
for argument in "$@"; do
    case "$argument" in
        *chan_user.c) chan_user_probe=1 ;;
        *console_input_probe.cpp) console_input_probe=1 ;;
        -Wp,-MD,*) has_dependency_file=1 ;;
    esac
done
use_xcode=0
if [ "$console_input_probe" -eq 1 ]; then
    use_xcode=1
fi
if [ "$chan_user_probe" -eq 1 ] && [ "$has_dependency_file" -eq 0 ]; then
    use_xcode=1
fi
if [ "$use_xcode" -eq 1 ]; then
    exec "$xcode_compiler" "$@"
fi
exec "$kernel_compiler" "$@"
"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(script, encoding="utf-8", newline="\n")
    path.chmod(
        path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
    )
    return path


def build_kernel_artifact(
    source: Path,
    work: Path,
    jobs: int,
    objcopy: Path,
    environment: dict[str, str],
) -> dict[str, Any]:
    shell_script = source / "kernel/mainline-6.18/scripts/source-location.sh"
    volume_root = work / "kernel/source-volume"
    volume_root.mkdir(parents=True, exist_ok=True)
    image = work / "kernel/mainline-6.18-source.apfs.asif"
    artifact_root = work / "kernel/artifacts"
    destination = artifact_root / KERNEL_DIRECTORY_NAME
    if destination.exists() or destination.is_symlink():
        return verify_kernel_artifact(source, destination, environment)
    kernel_cache = Path(environment.get("UML_KERNEL_CACHE_DIR", work / "kernel/cache"))
    mount = volume_root / "mount"
    kernel_source = mount / "linux"
    config = work / "kernel/source-location.conf"
    if not image.exists():
        command(
            [
                "diskutil",
                "image",
                "create",
                "blank",
                "--format",
                "ASIF",
                "--size",
                f"{KERNEL_VOLUME_GIB}g",
                "-fs",
                "None",
                image,
            ]
        )
        attached_output = command(
            ["diskutil", "image", "attach", "-noMount", image],
            capture=True,
        )
        attached_device = next(
            (
                fields[0]
                for line in attached_output.splitlines()
                if (fields := line.split())
                and re.fullmatch(r"/dev/disk[0-9]+", fields[0])
            ),
            None,
        )
        if attached_device is None:
            raise BuildError(
                "diskutil image attach did not report a whole disk for the kernel source image"
            )
        try:
            command(
                [
                    "/sbin/newfs_apfs",
                    "-e",
                    "-v",
                    "OldNewKernelSource",
                    attached_device,
                ]
            )
        finally:
            command(["hdiutil", "detach", attached_device])
    mounted = os.path.ismount(mount)
    attached = False
    if not mounted:
        mount.mkdir(parents=True, exist_ok=True)
        command(
            [
                "diskutil",
                "image",
                "attach",
                "-nobrowse",
                "-mountPoint",
                mount,
                image,
            ]
        )
        attached = True
    config.write_text(f"UML_KERNEL_SOURCE_DIR={kernel_source}\n", encoding="utf-8", newline="\n")
    scoped = dict(environment)
    macos_sdk = Path(
        command(
            ["xcrun", "--sdk", "macosx", "--show-sdk-path"],
            capture=True,
        ).strip()
    )
    if not macos_sdk.is_absolute() or not macos_sdk.is_dir():
        raise BuildError(f"xcrun did not report a valid macOS SDK path: {macos_sdk}")
    xcode_clang = resolve_xcode_tool("clang")
    kernel_compiler = resolve_kernel_compiler(scoped)
    inherit_kernel_llvm_tools(scoped, kernel_compiler)
    compiler_wrapper = write_darwin_uml_compiler_wrapper(
        work / "kernel/compiler/darwin-uml-cc",
        kernel_compiler,
        xcode_clang,
    )
    scoped["SDKROOT"] = str(macos_sdk)
    scoped["UML_KERNEL_CC"] = str(compiler_wrapper)
    scoped["UML_KERNEL_HOST_CC"] = str(xcode_clang)
    scoped["HOSTCXX"] = str(resolve_xcode_tool("clang++"))
    scoped["HOSTLD"] = str(resolve_xcode_tool("ld"))
    scoped["HOSTAR"] = str(resolve_xcode_tool("ar"))
    scoped["UML_KERNEL_SOURCE_CONFIG"] = str(config)
    scoped.setdefault("UML_KERNEL_CACHE_DIR", str(kernel_cache))
    scoped.setdefault(
        "UML_KERNEL_HOST_TOOLS_PREFIX",
        str(work / "dependencies/kernel-host-tools"),
    )
    try:
        command(
            [shell_script, "--config", config],
            env=scoped,
            capture=True,
        )
        command(
            [
                source / "kernel/mainline-6.18/scripts/prepare-source.sh",
                "--slice",
                KERNEL_SLICE,
                "--cache",
                kernel_cache,
            ],
            env=scoped,
        )
        kernel_build = work / "kernel/build"
        command(
            [
                source / "kernel/mainline-6.18/build/build-kernel.sh",
                "--slice",
                KERNEL_SLICE,
                "--build",
                kernel_build,
                "--product",
                "linux",
                "--jobs",
                str(jobs),
            ],
            env=scoped,
        )
        artifact_root.mkdir(parents=True, exist_ok=True)
        command(
            [
                PYTHON,
                "-B",
                source / "kernel/mainline-6.18/build/publish-artifact.py",
                "--source",
                kernel_source,
                "--build",
                kernel_build,
                "--slice",
                KERNEL_SLICE,
                "--product",
                "linux",
                "--output-root",
                artifact_root,
                "--release-id",
                KERNEL_RELEASE_ID,
                "--objcopy",
                objcopy,
            ],
            env=scoped,
        )
    finally:
        if attached or mounted:
            command(["hdiutil", "detach", mount])
        config.unlink(missing_ok=True)
        if mount.exists():
            try:
                mount.rmdir()
            except OSError:
                pass
    return verify_kernel_artifact(
        source,
        destination,
        environment,
    )


def _read_c_string(data: bytes, start: int, limit: int, label: str) -> str:
    if start < 0 or start >= limit:
        raise ValueError(f"invalid {label} string offset")
    end = data.find(b"\0", start, limit)
    if end < 0:
        raise ValueError(f"unterminated {label} string")
    try:
        return data[start:end].decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"non-UTF-8 {label} string") from error


def _validate_code_signature(data: bytes, offset: int, size: int) -> None:
    if offset > len(data) or size < 12 or size > len(data) - offset:
        raise ValueError("invalid code-signature range")
    limit = offset + size
    magic, length, count = struct.unpack_from(">III", data, offset)
    if magic != 0xFADE0CC0:
        raise ValueError("invalid code-signature superblob magic")
    if length < 12 or length > size or count > (length - 12) // 8:
        raise ValueError("invalid code-signature superblob header")
    for index in range(count):
        _, blob_offset = struct.unpack_from(">II", data, offset + 12 + index * 8)
        if blob_offset > length - 8:
            raise ValueError("invalid code-signature blob offset")
        blob_magic, blob_length = struct.unpack_from(">II", data, offset + blob_offset)
        if blob_length < 8 or blob_length > length - blob_offset:
            raise ValueError("invalid code-signature blob")
        if blob_magic == 0xFADE7171 and blob_length > length - blob_offset:
            raise ValueError("invalid entitlements blob")


def inspect_macho(data: bytes) -> dict[str, Any]:
    if len(data) < 32:
        raise ValueError("truncated Mach-O header")
    magic, cpu, subtype, filetype, count, command_size, flags, reserved = struct.unpack_from(
        "<8I", data
    )
    if magic != 0xFEEDFACF:
        raise ValueError("expected a thin little-endian 64-bit Mach-O file")
    if command_size > len(data) - 32:
        raise ValueError("Mach-O load-command table is out of bounds")
    end = 32 + command_size
    position = 32
    sections: dict[tuple[str, str], dict[str, int]] = {}
    dependencies: list[str] = []
    rpaths: list[str] = []
    build_version: tuple[int, int, int] | None = None
    uuid: str | None = None
    code_signature: tuple[int, int] | None = None
    symtab: tuple[int, int, int, int] | None = None
    id_name: str | None = None
    seen_build_version = 0
    for _ in range(count):
        if position + 8 > end:
            raise ValueError("truncated Mach-O load command")
        kind, length = struct.unpack_from("<II", data, position)
        if length < 8 or position + length > end:
            raise ValueError("invalid Mach-O load-command size")
        if kind == LC_SEGMENT_64:
            if length < 72:
                raise ValueError("truncated LC_SEGMENT_64 command")
            segment = data[position + 8 : position + 24].rstrip(b"\0").decode(
                "ascii", "replace"
            )
            section_count = struct.unpack_from("<I", data, position + 64)[0]
            if section_count > (length - 72) // 80:
                raise ValueError("invalid LC_SEGMENT_64 section table")
            for index in range(section_count):
                entry = position + 72 + index * 80
                section_name = data[entry : entry + 16].rstrip(b"\0").decode(
                    "ascii", "replace"
                )
                section_segment = data[entry + 16 : entry + 32].rstrip(b"\0").decode(
                    "ascii", "replace"
                )
                if section_segment != segment:
                    raise ValueError(
                        f"section {section_name} names segment {section_segment}, not {segment}"
                    )
                size, offset, alignment, relocations, relocation_count, section_flags = (
                    struct.unpack_from("<QIIIII", data, entry + 40)
                )
                zerofill = section_flags & 0xFF in ZEROFILL_SECTION_TYPES
                sections[(section_segment, section_name)] = {
                    "size": size,
                    "offset": offset,
                    "alignment": alignment,
                    "flags": section_flags,
                    "zerofill": zerofill,
                }
        elif kind == LC_BUILD_VERSION:
            if length < 24:
                raise ValueError("truncated LC_BUILD_VERSION command")
            seen_build_version += 1
            build_version = struct.unpack_from("<III", data, position + 8)
        elif kind == LC_RPATH:
            path = _read_c_string(data, position + 12, position + length, "LC_RPATH path")
            rpaths.append(path)
        elif kind in DYLIB_COMMANDS:
            if length < 24:
                raise ValueError("truncated LC_LOAD_DYLIB command")
            name_offset = struct.unpack_from("<I", data, position + 8)[0]
            dependencies.append(
                _read_c_string(data, position + name_offset, position + length, "dylib name")
            )
        elif kind == LC_ID_DYLIB:
            if length < 24:
                raise ValueError("truncated LC_ID_DYLIB command")
            name_offset = struct.unpack_from("<I", data, position + 8)[0]
            id_name = _read_c_string(
                data, position + name_offset, position + length, "dylib identifier"
            )
        elif kind == LC_SYMTAB:
            if length < 24:
                raise ValueError("truncated LC_SYMTAB command")
            symtab = struct.unpack_from("<IIII", data, position + 8)
        elif kind == LC_UUID:
            if length < 24:
                raise ValueError("truncated LC_UUID command")
            uuid = data[position + 8 : position + 24].hex()
        elif kind == LC_CODE_SIGNATURE:
            if length < 16:
                raise ValueError("truncated LC_CODE_SIGNATURE command")
            code_signature = struct.unpack_from("<II", data, position + 8)
            _validate_code_signature(data, *code_signature)
        position += length
    if position != end:
        raise ValueError("Mach-O load-command sizes do not match sizeofcmds")
    if seen_build_version > 1:
        raise ValueError("Mach-O has more than one LC_BUILD_VERSION command")
    symbols: set[str] = set()
    exports: set[str] = set()
    if symtab is not None:
        symbol_offset, symbol_count, string_offset, string_size = symtab
        if symbol_count > 4096 * 1024:
            raise ValueError("Mach-O symbol table has an unreasonable symbol count")
        if (
            symbol_offset > len(data)
            or symbol_count * 16 > len(data) - symbol_offset
            or string_offset > len(data)
            or string_size > len(data) - string_offset
        ):
            raise ValueError("Mach-O symbol table is out of bounds")
        strings = data[string_offset : string_offset + string_size]
        for index in range(symbol_count):
            name_offset, symbol_type = struct.unpack_from(
                "<IB", data, symbol_offset + index * 16
            )
            if name_offset >= string_size:
                raise ValueError("Mach-O symbol name offset is out of bounds")
            name_end = strings.find(b"\0", name_offset)
            if name_end < 0:
                raise ValueError("Mach-O symbol name is unterminated")
            try:
                name = strings[name_offset:name_end].decode("utf-8")
            except UnicodeDecodeError as error:
                raise ValueError("Mach-O symbol name is not UTF-8") from error
            symbols.add(name)
            if symbol_type & 0x01 and symbol_type & 0x0E:
                exports.add(name)
    return {
        "cpu_type": cpu,
        "cpu_subtype": subtype,
        "architecture": "arm64" if cpu == CPU_TYPE_ARM64 else f"cpu-{cpu:#x}",
        "filetype": filetype,
        "flags": flags,
        "reserved": reserved,
        "sections": sections,
        "dependencies": dependencies,
        "rpaths": rpaths,
        "build_version": build_version,
        "uuid": uuid,
        "code_signature": code_signature,
        "id_name": id_name,
        "symbols": symbols,
        "exports": exports,
    }


def section_bytes(data: bytes, macho: dict[str, Any], key: tuple[str, str]) -> bytes | None:
    info = macho["sections"].get(key)
    if info is None:
        return None
    if info["zerofill"]:
        return b"\0" * info["size"]
    offset = info["offset"]
    size = info["size"]
    if offset > len(data) or size > len(data) - offset:
        raise ValueError(f"Mach-O section {key[0]},{key[1]} is out of bounds")
    return data[offset : offset + size]


def host_bytes(data: bytes, macho: dict[str, Any]) -> list[bytes]:
    carrier = macho["sections"].get(KERNEL_SECTION)
    if carrier is None:
        return [data]
    offset = carrier["offset"]
    size = carrier["size"]
    if offset > len(data) or size > len(data) - offset:
        raise ValueError("Mach-O kernel carrier section is out of bounds")
    return [data[:offset], data[offset + size :]]


def _major_version(value: int) -> int:
    return value >> 16


def _apple_version(value: int) -> str:
    major = value >> 16
    minor = (value >> 8) & 0xFF
    patch = value & 0xFF
    return f"{major}.{minor}.{patch}"


def _validate_dylib_header(macho: dict[str, Any], label: str) -> None:
    if macho["architecture"] != "arm64":
        raise ValueError(f"{label} is not arm64")
    if macho["filetype"] != MH_DYLIB:
        raise ValueError(f"{label} is not MH_DYLIB")
    build_version = macho["build_version"]
    if build_version is None:
        raise ValueError(f"{label} has no LC_BUILD_VERSION")
    platform_id, minimum, sdk = build_version
    if platform_id != 2:
        raise ValueError(f"{label} is not built for the iOS device platform")
    if _major_version(minimum) != 26:
        raise ValueError(f"{label} must target iOS 26, got iOS {_apple_version(minimum)}")
    if _major_version(sdk) != 27:
        raise ValueError(f"{label} must be built with the iOS 27 SDK")


def _signature_present(macho: dict[str, Any]) -> bool:
    return macho["code_signature"] is not None


def verify_codesign(binary: Path, framework: Path, label: str) -> None:
    failures: list[str] = []
    for target in (binary, framework):
        try:
            command(
                ["codesign", "--verify", "--strict", target],
                capture=True,
            )
            return
        except BuildError as error:
            failures.append(str(error))
    raise BuildError(
        f"{label} code signature failed strict verification: {'; '.join(failures)}"
    )


def _forbidden_exports(macho: dict[str, Any], label: str) -> None:
    forbidden = sorted(
        symbol
        for symbol in macho["exports"]
        if any(pattern.search(symbol) for pattern in FORBIDDEN_EXPORT_PATTERNS)
    )
    if forbidden:
        raise ValueError(f"{label} exports disallowed runtime code: {', '.join(forbidden[:6])}")


def _forbidden_markers(data: bytes, macho: dict[str, Any], label: str) -> None:
    regions = host_bytes(data, macho)
    found = [
        marker.decode("ascii")
        for marker in FORBIDDEN_HOST_MARKERS
        if any(marker in region for region in regions)
    ]
    if found:
        raise ValueError(f"{label} carries disallowed host markers: {', '.join(found)}")


def _read_info_plist(framework: Path) -> dict[str, Any]:
    path = framework / "Info.plist"
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"{framework} has no regular Info.plist")
    try:
        value = plistlib.loads(path.read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError) as error:
        raise ValueError(f"{framework} has an unreadable Info.plist: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"{framework} Info.plist is not a dictionary")
    return value


def _validate_info_fields(
    framework: Path,
    *,
    executable: str,
    identifier: str,
    minimum_major: int,
    short_version: str | None = None,
    bundle_version: str | None = None,
) -> dict[str, Any]:
    info = _read_info_plist(framework)
    if info.get("CFBundleExecutable") != executable:
        raise ValueError(f"{framework} CFBundleExecutable does not name {executable}")
    if info.get("CFBundleIdentifier") != identifier:
        raise ValueError(
            f"{framework} CFBundleIdentifier is {info.get('CFBundleIdentifier')!r}, "
            f"expected {identifier!r}"
        )
    for key in ("CFBundleShortVersionString", "CFBundleVersion"):
        value = info.get(key)
        if not isinstance(value, str) or not value:
            raise ValueError(f"{framework} Info.plist has empty {key}")
    if short_version is not None and info.get("CFBundleShortVersionString") != short_version:
        raise ValueError(
            f"{framework} CFBundleShortVersionString is {info.get('CFBundleShortVersionString')!r}, "
            f"expected {short_version!r}"
        )
    if bundle_version is not None and info.get("CFBundleVersion") != bundle_version:
        raise ValueError(
            f"{framework} CFBundleVersion is {info.get('CFBundleVersion')!r}, "
            f"expected {bundle_version!r}"
        )
    minimum = info.get("MinimumOSVersion")
    if not isinstance(minimum, str) or not DOTTED_VERSION.fullmatch(minimum):
        raise ValueError(f"{framework} Info.plist MinimumOSVersion is invalid: {minimum!r}")
    if int(minimum.split(".", 1)[0]) != minimum_major:
        raise ValueError(f"{framework} Info.plist MinimumOSVersion is not {minimum_major}.0")
    return info


def _validate_privacy(framework: Path, source: Path, manifest_name: str) -> dict[str, Any]:
    source_path = source / "Kernarium/PrivacyManifests" / f"{manifest_name}.xcprivacy"
    staged_path = framework / "PrivacyInfo.xcprivacy"
    if not source_path.is_file() or source_path.is_symlink():
        raise ValueError(f"missing pinned privacy manifest: {source_path}")
    if not staged_path.is_file() or staged_path.is_symlink():
        raise ValueError(f"{framework} has no regular PrivacyInfo.xcprivacy")
    expected = source_path.read_bytes()
    actual = staged_path.read_bytes()
    if actual != expected:
        raise ValueError(f"{framework} PrivacyInfo.xcprivacy differs from the pinned manifest")
    return {
        "source": str(source_path),
        "source_sha256": sha256_bytes(expected),
        "staged_sha256": sha256_bytes(actual),
    }


def _validate_uuid(macho: dict[str, Any], label: str) -> str:
    if not macho["uuid"]:
        raise ValueError(f"{label} has no LC_UUID")
    return macho["uuid"]


def validate_dsym(
    dSYM: Path,
    binary_uuid: str,
    *,
    label: str,
    kernel_vmlinux: Path | None = None,
    require_kernel_marker: bool = False,
) -> dict[str, Any]:
    name = label
    dwarf = dSYM / "Contents/Resources/DWARF" / name
    if not dSYM.is_dir() or dSYM.is_symlink() or not dwarf.is_file() or dwarf.is_symlink():
        raise ValueError(f"{dSYM} is missing its DWARF file for {name}")
    data = dwarf.read_bytes()
    macho = inspect_macho(data)
    if macho["architecture"] != "arm64":
        raise ValueError(f"{dwarf} is not an arm64 dSYM")
    if macho["filetype"] != MH_DSYM:
        raise ValueError(f"{dwarf} is not an MH_DSYM file")
    dSYM_uuid = _validate_uuid(macho, str(dwarf))
    if dSYM_uuid != binary_uuid:
        raise ValueError(f"{dwarf} UUID {dSYM_uuid} does not match binary UUID {binary_uuid}")
    debug_info = section_bytes(data, macho, ("__DWARF", "__debug_info"))
    if not debug_info:
        raise ValueError(f"{dwarf} carries no DWARF debug information")
    marker = "___uml_kernel_symbols"
    if require_kernel_marker and marker not in macho["symbols"]:
        raise ValueError(f"{dwarf} does not carry the embedded-kernel symbol marker")
    if not require_kernel_marker and marker in macho["symbols"]:
        raise ValueError(f"{dwarf} unexpectedly carries the embedded-kernel symbol marker")
    kernel_report: dict[str, Any] | None = None
    if kernel_vmlinux is not None:
        expected_kernel = kernel_vmlinux.read_bytes()
        carrier = macho["sections"].get(KERNEL_SECTION)
        if carrier is None:
            raise ValueError(f"{dwarf} has no __TEXT,__uml_elf kernel carrier section")
        if carrier["size"] != len(expected_kernel):
            raise ValueError(
                f"{dwarf} kernel carrier is {carrier['size']} bytes, "
                f"expected {len(expected_kernel)}"
            )
        kernel_report = {
            "section": list(KERNEL_SECTION),
            "size_bytes": len(expected_kernel),
            "sha256": sha256_bytes(expected_kernel),
            "kernel_symbol_marker": marker,
        }
    return {
        "path": str(dSYM),
        "dwarf_path": str(dwarf),
        "dwarf_sha256": sha256_bytes(data),
        "uuid": dSYM_uuid,
        "debug_info_size_bytes": len(debug_info),
        "kernel_symbols": kernel_report,
    }


def validate_runtime_framework(
    framework: Path,
    dSYM: Path,
    kernel_vmlinux: Path,
    source: Path,
) -> dict[str, Any]:
    try:
        binary = framework / RUNTIME_FRAMEWORK
        if framework.is_symlink() or not framework.is_dir() or binary.is_symlink() or not binary.is_file():
            raise ValueError(f"runtime framework is incomplete: {framework}")
        data = binary.read_bytes()
        macho = inspect_macho(data)
        _validate_dylib_header(macho, str(binary))
        code_signature = _signature_present(macho)
        if macho["id_name"] != EXPECTED_RUNTIME_INSTALL_NAME:
            raise ValueError(
                f"{binary} install name is {macho['id_name']!r}, "
                f"expected {EXPECTED_RUNTIME_INSTALL_NAME!r}"
            )
        if macho["rpaths"] != ["@loader_path/.."]:
            raise ValueError(
                f"{binary} has invalid runtime rpaths: {', '.join(macho['rpaths']) or 'none'}"
            )
        dependencies = set(macho["dependencies"])
        missing = sorted(set(REQUIRED_RUNTIME_DEPENDENCIES) - dependencies)
        if missing:
            raise ValueError(f"{binary} is missing required dependencies: {', '.join(missing)}")
        rpath_dependencies = {
            dependency for dependency in dependencies if dependency.startswith("@rpath/")
        }
        extra = sorted(rpath_dependencies - set(REQUIRED_RUNTIME_DEPENDENCIES))
        if extra:
            raise ValueError(
                f"{binary} depends on undeclared @rpath frameworks: {', '.join(extra)}"
            )
        for dependency in dependencies:
            if any(marker in dependency for marker in FORBIDDEN_DEPENDENCY_MARKERS):
                raise ValueError(f"{binary} depends on disallowed library: {dependency}")
        missing_exports = sorted(set(REQUIRED_RUNTIME_EXPORTS) - macho["exports"])
        if missing_exports:
            raise ValueError(
                f"{binary} is missing mandatory host exports: {', '.join(missing_exports)}"
            )
        _forbidden_exports(macho, str(binary))
        _forbidden_markers(data, macho, str(binary))
        present_forbidden = [
            list(key) for key in FORBIDDEN_RUNTIME_SECTIONS if key in macho["sections"]
        ]
        if present_forbidden:
            raise ValueError(
                f"{binary} retains boot-base carrier sections: {present_forbidden}"
            )
        expected_kernel = kernel_vmlinux.read_bytes()
        carrier = section_bytes(data, macho, KERNEL_SECTION)
        if carrier is None:
            raise ValueError(f"{binary} has no __TEXT,__uml_elf kernel carrier")
        if carrier != expected_kernel:
            raise ValueError(f"{binary} kernel carrier does not match the accepted vmlinux")
        if "___uml_kernel_symbols" in macho["symbols"]:
            raise ValueError(f"{binary} carries the dSYM-only embedded-kernel symbol marker")
        expected_api = read_runtime_api_version(source)
        stamps = {int(value) for value in API_STAMP.findall(data)}
        if stamps != {expected_api}:
            raise ValueError(
                f"{binary} runtime API stamp is {sorted(stamps)}, expected {expected_api}"
            )
        info = _validate_info_fields(
            framework,
            executable=RUNTIME_FRAMEWORK,
            identifier="com.imxieyi.KRuntime-6-18-4K",
            minimum_major=26,
            short_version="6.18",
            bundle_version=str(expected_api),
        )
        privacy = _validate_privacy(framework, source, "KRuntime")
        binary_uuid = _validate_uuid(macho, str(binary))
        dSYM_report = validate_dsym(
            dSYM,
            binary_uuid,
            label=RUNTIME_FRAMEWORK,
            kernel_vmlinux=kernel_vmlinux,
            require_kernel_marker=True,
        )
        return {
            "path": str(framework),
            "binary_path": str(binary),
            "binary_sha256": sha256_bytes(data),
            "binary_size_bytes": len(data),
            "architecture": macho["architecture"],
            "filetype": "MH_DYLIB",
            "platform": macho["build_version"][0],
            "minimum_ios": _apple_version(macho["build_version"][1]),
            "sdk": _apple_version(macho["build_version"][2]),
            "uuid": binary_uuid,
            "code_signature": code_signature,
            "exports": list(REQUIRED_RUNTIME_EXPORTS),
            "rpaths": macho["rpaths"],
            "dependencies": sorted(macho["dependencies"]),
            "required_dependencies": list(REQUIRED_RUNTIME_DEPENDENCIES),
            "image_boot_only": True,
            "boot_base_sections_absent": True,
            "kernel_carrier": {
                "section": list(KERNEL_SECTION),
                "size_bytes": len(expected_kernel),
                "sha256": sha256_bytes(expected_kernel),
            },
            "info": {
                "bundle_identifier": info["CFBundleIdentifier"],
                "short_version": info["CFBundleShortVersionString"],
                "bundle_version": info["CFBundleVersion"],
                "minimum_os": info["MinimumOSVersion"],
            },
            "privacy": privacy,
            "dSYM": dSYM_report,
        }
    except (OSError, ValueError) as error:
        raise BuildError(f"invalid Kernarium runtime framework: {error}") from error


def validate_gpu_framework(
    framework: Path,
    dSYM: Path,
    source: Path,
    name: str,
) -> dict[str, Any]:
    try:
        binary = framework / name
        if framework.is_symlink() or not framework.is_dir() or binary.is_symlink() or not binary.is_file():
            raise ValueError(f"GPU framework is incomplete: {framework}")
        data = binary.read_bytes()
        macho = inspect_macho(data)
        _validate_dylib_header(macho, str(binary))
        code_signature = _signature_present(macho)
        expected_id = f"@rpath/{name}.framework/{name}"
        if macho["id_name"] != expected_id:
            raise ValueError(f"{binary} install name is {macho['id_name']!r}, expected {expected_id!r}")
        for dependency in macho["dependencies"]:
            if any(marker in dependency for marker in FORBIDDEN_DEPENDENCY_MARKERS):
                raise ValueError(f"{binary} depends on disallowed library: {dependency}")
        _forbidden_exports(macho, str(binary))
        _forbidden_markers(data, macho, str(binary))
        present_forbidden = [
            list(key) for key in FORBIDDEN_RUNTIME_SECTIONS if key in macho["sections"]
        ]
        if present_forbidden:
            raise ValueError(f"{binary} carries boot-base carrier sections")
        if KERNEL_SECTION in macho["sections"]:
            raise ValueError(f"{binary} unexpectedly carries the embedded-kernel section")
        if "___uml_kernel_symbols" in macho["symbols"]:
            raise ValueError(f"{binary} unexpectedly carries the embedded-kernel symbol marker")
        info = _validate_info_fields(
            framework,
            executable=name,
            identifier=GPU_BUNDLE_IDENTIFIERS[name],
            minimum_major=26,
        )
        privacy = _validate_privacy(framework, source, name)
        binary_uuid = _validate_uuid(macho, str(binary))
        dSYM_report = validate_dsym(
            dSYM,
            binary_uuid,
            label=name,
            require_kernel_marker=False,
        )
        return {
            "path": str(framework),
            "binary_path": str(binary),
            "binary_sha256": sha256_bytes(data),
            "binary_size_bytes": len(data),
            "architecture": macho["architecture"],
            "filetype": "MH_DYLIB",
            "platform": macho["build_version"][0],
            "minimum_ios": _apple_version(macho["build_version"][1]),
            "sdk": _apple_version(macho["build_version"][2]),
            "uuid": binary_uuid,
            "code_signature": code_signature,
            "install_name": macho["id_name"],
            "dependencies": sorted(macho["dependencies"]),
            "info": {
                "bundle_identifier": info["CFBundleIdentifier"],
                "short_version": info["CFBundleShortVersionString"],
                "bundle_version": info["CFBundleVersion"],
                "minimum_os": info["MinimumOSVersion"],
            },
            "privacy": privacy,
            "dSYM": dSYM_report,
        }
    except (OSError, ValueError) as error:
        raise BuildError(f"invalid packaged GPU framework {name}: {error}") from error


def pinned_checks(
    source: Path,
    stage: Path,
    environment: dict[str, str],
) -> dict[str, dict[str, Any]]:
    runtime_framework = stage / f"{RUNTIME_FRAMEWORK}.framework"
    runtime_binary = runtime_framework / RUNTIME_FRAMEWORK
    commands = (
        (
            "runtime_api_version",
            [
                PYTHON,
                "-B",
                source / "scripts/check-runtime-api-version.py",
                runtime_framework,
            ],
        ),
        (
            "host_name_audio_output_absent",
            [
                PYTHON,
                "-B",
                source / "scripts/check-host-name.py",
                "--absent",
                "KERNARIUM_AUDIO_OUTPUT",
                runtime_binary,
            ],
        ),
        (
            "privacy_manifests",
            [
                PYTHON,
                "-B",
                source / "scripts/check-privacy-manifests.py",
                stage,
            ],
        ),
        (
            "software_renderer_absent",
            [
                PYTHON,
                "-B",
                source / "scripts/check-software-renderer.py",
                "--absent",
                stage,
            ],
        ),
        (
            "fexcore_absent",
            [
                PYTHON,
                "-B",
                source / "scripts/check-no-fexcore.py",
                stage,
            ],
        ),
        (
            "x86_engine_absent",
            [
                PYTHON,
                "-B",
                source / "scripts/check-no-x86-engine.py",
                stage,
            ],
        ),
        (
            "aot_diagnostics_absent",
            [
                PYTHON,
                "-B",
                source / "scripts/check-no-aot-diagnostics.py",
                stage,
            ],
        ),
    )
    report: dict[str, dict[str, Any]] = {}
    for name, args in commands:
        output = command(args, env=environment, capture=True).strip()
        report[name] = {
            "passed": True,
            "result": output,
        }
    return report


def collect_tree(root: Path) -> tuple[list[dict[str, Any]], str]:
    if root.is_symlink() or not root.is_dir():
        raise BuildError(f"bundle root is not a regular directory: {root}")
    entries: list[dict[str, Any]] = []
    digest = hashlib.sha256()
    paths = sorted(root.rglob("*"), key=lambda path: path.relative_to(root).as_posix())
    for path in paths:
        relative = path.relative_to(root).as_posix()
        metadata = path.lstat()
        if stat.S_ISLNK(metadata.st_mode):
            raise BuildError(f"packaged framework bundle contains a symlink: {path}")
        mode = stat.S_IMODE(metadata.st_mode)
        if stat.S_ISDIR(metadata.st_mode):
            digest.update(f"d 0{mode:o} {relative}\n".encode("utf-8"))
            continue
        if not stat.S_ISREG(metadata.st_mode):
            raise BuildError(f"packaged framework bundle contains a special file: {path}")
        file_digest = sha256_file(path)
        digest.update(f"f 0{mode:o} {relative} {file_digest}\n".encode("utf-8"))
        entries.append(
            {
                "path": relative,
                "size_bytes": metadata.st_size,
                "mode": f"{mode:04o}",
                "sha256": file_digest,
            }
        )
    return entries, digest.hexdigest()


def publish_directory(
    stage: Path,
    destination: Path,
    publisher: Path,
    environment: dict[str, str],
) -> None:
    status, _ = run_command(
        [PYTHON, "-B", publisher, stage, destination],
        env=environment,
        capture=True,
        accept=(0, 1),
    )
    if status == 0:
        return
    run_command(
        [PYTHON, "-B", publisher, "--swap", stage, destination],
        env=environment,
        capture=True,
    )
    shutil.rmtree(stage)


def framework_receipt(
    name: str,
    framework: Path,
    dSYM: Path,
    source_binary_sha256: str,
    validation: dict[str, Any],
) -> dict[str, Any]:
    files, tree_sha256 = collect_tree(framework)
    dsym_files, dsym_tree_sha256 = collect_tree(dSYM)
    binary = framework / name
    dwarf = dSYM / "Contents/Resources/DWARF" / name
    return {
        "framework_name": framework.name,
        "path": str(framework),
        "binary_path": str(binary),
        "binary_size_bytes": binary.stat().st_size,
        "binary_sha256": sha256_file(binary),
        "source_binary_sha256": source_binary_sha256,
        "tree_sha256": tree_sha256,
        "dSYM_path": str(dSYM),
        "dSYM_dwarf_path": str(dwarf),
        "dSYM_dwarf_sha256": sha256_file(dwarf),
        "dSYM_tree_sha256": dsym_tree_sha256,
        "info_plist_sha256": sha256_file(framework / "Info.plist"),
        "privacy_manifest_sha256": sha256_file(framework / "PrivacyInfo.xcprivacy"),
        "files": files,
        "dSYM_files": dsym_files,
        "validation": validation,
    }


def stage_and_publish(
    source: Path,
    work: Path,
    output_dir: Path,
    runtime_framework: Path,
    runtime_dSYM: Path,
    gpu_prefix: Path,
    kernel: dict[str, Any],
    environment: dict[str, str],
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    runtime_binary = runtime_framework / RUNTIME_FRAMEWORK
    if (
        runtime_framework.is_symlink()
        or not runtime_framework.is_dir()
        or runtime_binary.is_symlink()
        or not runtime_binary.is_file()
    ):
        raise BuildError(f"CMake did not produce the runtime framework: {runtime_framework}")
    if runtime_dSYM.is_symlink() or not runtime_dSYM.is_dir():
        raise BuildError(f"CMake did not produce the runtime dSYM: {runtime_dSYM}")
    gpu_sources: dict[str, tuple[Path, Path]] = {}
    for name in GPU_FRAMEWORKS:
        framework = gpu_prefix / "Frameworks" / f"{name}.framework"
        dSYM = gpu_prefix / "dSYMs" / f"{name}.framework.dSYM"
        if not framework.is_dir() or framework.is_symlink():
            raise BuildError(f"verified GPU prefix lacks {name}.framework: {framework}")
        if not dSYM.is_dir() or dSYM.is_symlink():
            raise BuildError(f"verified GPU prefix lacks {name}.framework.dSYM: {dSYM}")
        gpu_sources[name] = (framework, dSYM)

    source_binary_hashes = {
        RUNTIME_FRAMEWORK: sha256_file(runtime_binary),
        **{name: sha256_file(framework / name) for name, (framework, _) in gpu_sources.items()},
    }
    output_dir = output_dir.expanduser()
    if output_dir.is_symlink():
        raise BuildError(f"output directory must not be a symlink: {output_dir}")
    output_dir = absolute_path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".ios-arm64-stage.", dir=output_dir))
    published = False
    try:
        shutil.copytree(
            runtime_framework,
            stage / f"{RUNTIME_FRAMEWORK}.framework",
            symlinks=True,
        )
        (stage / "dSYMs").mkdir()
        shutil.copytree(
            runtime_dSYM,
            stage / "dSYMs" / f"{RUNTIME_FRAMEWORK}.framework.dSYM",
            symlinks=True,
        )
        for name, (framework, dSYM) in gpu_sources.items():
            shutil.copytree(framework, stage / f"{name}.framework", symlinks=True)
            shutil.copytree(
                dSYM,
                stage / "dSYMs" / f"{name}.framework.dSYM",
                symlinks=True,
            )

        manifests = {RUNTIME_FRAMEWORK: "KRuntime", **{name: name for name in GPU_FRAMEWORKS}}
        for name, manifest_name in manifests.items():
            source_manifest = source / "Kernarium/PrivacyManifests" / f"{manifest_name}.xcprivacy"
            if source_manifest.is_symlink() or not source_manifest.is_file():
                raise BuildError(f"missing pinned privacy manifest: {source_manifest}")
            staged_manifest = stage / f"{name}.framework/PrivacyInfo.xcprivacy"
            if staged_manifest.is_symlink():
                raise BuildError(
                    f"framework contains a symbolic PrivacyInfo.xcprivacy: {staged_manifest}"
                )
            shutil.copyfile(source_manifest, staged_manifest)

        kernel_vmlinux = Path(kernel["vmlinux"])
        pre_strip_validations = {
            RUNTIME_FRAMEWORK: validate_runtime_framework(
                stage / f"{RUNTIME_FRAMEWORK}.framework",
                stage / "dSYMs" / f"{RUNTIME_FRAMEWORK}.framework.dSYM",
                kernel_vmlinux,
                source,
            )
        }
        for name in GPU_FRAMEWORKS:
            pre_strip_validations[name] = validate_gpu_framework(
                stage / f"{name}.framework",
                stage / "dSYMs" / f"{name}.framework.dSYM",
                source,
                name,
            )
        for name in PACKAGED_FRAMEWORKS:
            framework = stage / f"{name}.framework"
            if pre_strip_validations[name]["code_signature"]:
                verify_codesign(framework / name, framework, name)

        for name in PACKAGED_FRAMEWORKS:
            command(["xcrun", "strip", "-S", stage / f"{name}.framework" / name])

        runtime_validation = validate_runtime_framework(
            stage / f"{RUNTIME_FRAMEWORK}.framework",
            stage / "dSYMs" / f"{RUNTIME_FRAMEWORK}.framework.dSYM",
            kernel_vmlinux,
            source,
        )
        gpu_validations = {
            name: validate_gpu_framework(
                stage / f"{name}.framework",
                stage / "dSYMs" / f"{name}.framework.dSYM",
                source,
                name,
            )
            for name in GPU_FRAMEWORKS
        }
        validations = {RUNTIME_FRAMEWORK: runtime_validation, **gpu_validations}
        for name in PACKAGED_FRAMEWORKS:
            framework = stage / f"{name}.framework"
            if validations[name]["code_signature"]:
                verify_codesign(framework / name, framework, name)
        checks = pinned_checks(source, stage, environment)
        for name in PACKAGED_FRAMEWORKS:
            collect_tree(stage / f"{name}.framework")
            collect_tree(stage / "dSYMs" / f"{name}.framework.dSYM")
        destination = output_dir / "ios-arm64"
        if destination.is_symlink():
            raise BuildError(f"packaged slice destination must not be a symlink: {destination}")
        publish_directory(
            stage,
            destination,
            source / "dependencies/publish-prefix.py",
            environment,
        )
        published = True
        frameworks: dict[str, Any] = {}
        framework_binaries: dict[str, Any] = {}
        for name in PACKAGED_FRAMEWORKS:
            framework = destination / f"{name}.framework"
            dSYM = destination / "dSYMs" / f"{name}.framework.dSYM"
            report = framework_receipt(
                name,
                framework,
                dSYM,
                source_binary_hashes[name],
                validations[name],
            )
            frameworks[name] = report
            framework_binaries[name] = {
                "framework": framework.name,
                "path": str(framework / name),
                "binary_sha256": report["binary_sha256"],
                "code_signature": validations[name]["code_signature"],
                "size_bytes": report["binary_size_bytes"],
            }
        return (
            destination,
            {
                "slice": str(destination),
                "frameworks": frameworks,
                "framework_binaries": framework_binaries,
                "checks": checks,
                "runtime": runtime_validation,
            },
            {"checks": checks, "runtime": runtime_validation},
        )
    finally:
        if not published and stage.exists():
            shutil.rmtree(stage)


def build(
    source: Path,
    work: Path,
    output_dir: Path,
    receipt: Path,
    *,
    kernel_artifact: Path | None = None,
    apple_gpu_prefix: Path | None = None,
    ios_network_prefix: Path | None = None,
    host_tools_prefix: Path | None = None,
    jobs: int = DEFAULT_JOBS,
    min_free_gb: float = DEFAULT_MIN_FREE_GIB,
    stop_after: str = "framework",
) -> dict[str, Any]:
    require_positive_jobs(jobs)
    if stop_after not in STAGES:
        raise BuildError(f"unknown stage: {stop_after}")
    patch_sha = verify_patch()
    try:
        source = source.expanduser().resolve(strict=True)
    except OSError as error:
        raise BuildError(f"Kernarium source is unavailable: {source}: {error}") from error
    work = work.expanduser().resolve(strict=False)
    output_dir = output_dir.expanduser()
    if output_dir.is_symlink():
        raise BuildError(f"output directory must not be a symlink: {output_dir}")
    output_dir = absolute_path(output_dir)
    receipt = receipt.expanduser().resolve(strict=False)
    check_output_paths(source, work, output_dir, receipt)
    host = validate_host()
    commit = verify_source(source)
    descriptor = load_kernel_descriptor(source)
    disk = check_disk_space(work, min_free_gb)
    policy = signature_policy_report()
    work.mkdir(parents=True, exist_ok=True)
    environment = base_environment(work)
    stage_index = STAGES.index(stop_after)

    report: dict[str, Any] = {
        "schema": 1,
        "complete": False,
        "scope": (
            "Kernarium image-boot-only iOS 27 device framework set and sibling GPU frameworks; "
            "no Android runtime, no guest launch, iDroid guest-signature parity"
        ),
        "source": {
            "repository": SOURCE_REPOSITORY,
            "commit": commit,
            "patch": {
                "path": str(PATCH.relative_to(ROOT)),
                "sha256": patch_sha,
                "changed_files": sorted(PATCH_CHANGED_FILES),
                "feature": (
                    "Linux image boot only; no boot-base archive or generic initramfs; "
                    "Homebrew bison and flex retained in Mesa clean builds"
                ),
            },
        },
        "host": host,
        "disk": disk,
        "output": {
            "package_root": str(output_dir),
            "slice": str(output_dir / "ios-arm64"),
            "frameworks": [f"{name}.framework" for name in PACKAGED_FRAMEWORKS],
        },
        "kernel_descriptor": descriptor,
        "android_guest_built": False,
        "android_runtime_packaged": False,
        "ios_userspace_boot_proven": False,
        **policy,
    }

    def finish_partial(stage_name: str) -> dict[str, Any]:
        report["complete"] = False
        report["stopped_after"] = stage_name
        next_index = STAGES.index(stage_name) + 1
        report["next_stage"] = STAGES[next_index] if next_index < len(STAGES) else None
        write_json_atomic(receipt, report)
        return report

    kernel_reused = kernel_artifact is not None
    if kernel_reused and stop_after in ("kernel", "framework"):
        assert kernel_artifact is not None
        report["kernel"] = verify_kernel_artifact(source, kernel_artifact, environment)
    if not kernel_reused and stage_index >= STAGES.index("kernel"):
        environment["UML_KERNEL_OBJCOPY"] = str(resolve_llvm_objcopy(environment))

    if not kernel_reused:
        host_prefix = absolute_path(
            host_tools_prefix or (work / "dependencies/kernel-host-tools")
        )
        environment["UML_KERNEL_HOST_TOOLS_PREFIX"] = str(host_prefix)
        if host_prefix.exists() or host_tools_prefix is not None:
            if host_tools_prefix is not None and not host_prefix.exists():
                raise BuildError(f"kernel host-tools prefix does not exist: {host_prefix}")
            ensure_prefix_absent_or_directory(host_prefix, "kernel host tools")
            command(
                [
                    source / "dependencies/build-kernel-host-tools.sh",
                    "--verify-only",
                    "--output",
                    host_prefix,
                ],
                env=environment,
                capture=True,
            )
            report["dependencies"] = {
                "host_tools": {"prefix": str(host_prefix), "reused_existing": True}
            }
        else:
            report["dependencies"] = {
                "host_tools": ensure_host_tools(source, work, jobs, environment)
            }
        if stop_after == "host-tools":
            return finish_partial(stop_after)
    else:
        report["dependencies"] = {
            "host_tools": {
                "prefix": None,
                "required": False,
                "reason": "using prebuilt accepted kernel artifact",
            }
        }
        if stop_after == "host-tools":
            return finish_partial(stop_after)

    gpu_prefix = (
        absolute_path(apple_gpu_prefix)
        if apple_gpu_prefix is not None
        else work / "dependencies/apple-gpu-ios-device-arm64"
    )
    environment["UML_APPLE_GPU_DEPENDENCY_PREFIX"] = str(gpu_prefix)
    if apple_gpu_prefix is not None:
        if not gpu_prefix.exists():
            raise BuildError(f"Apple GPU prefix does not exist: {gpu_prefix}")
        ensure_prefix_absent_or_directory(gpu_prefix, "Apple GPU")
        command(
            [
                source / "dependencies/build-apple-gpu.sh",
                "--platform",
                "ios",
                "--prefix",
                gpu_prefix,
                "--verify-only",
            ],
            env=environment,
            capture=True,
        )
        gpu_report = {"prefix": str(gpu_prefix), "reused_existing": True}
    else:
        with patched_source(source, work) as (gpu_source, verified_patch_sha):
            if verified_patch_sha != patch_sha:
                raise BuildError("image-boot-only patch changed during the GPU build")
            gpu_report = ensure_apple_gpu(gpu_source, work, jobs, environment)
    report["dependencies"]["apple_gpu"] = gpu_report
    if stop_after == "gpu":
        return finish_partial(stop_after)

    network_prefix = (
        absolute_path(ios_network_prefix)
        if ios_network_prefix is not None
        else work / "dependencies/ios-network-ios-device-arm64"
    )
    environment["UML_IOS_NETWORK_DEPENDENCY_PREFIX"] = str(network_prefix)
    if ios_network_prefix is not None:
        if not network_prefix.exists():
            raise BuildError(f"iOS network prefix does not exist: {network_prefix}")
        ensure_prefix_absent_or_directory(network_prefix, "iOS network")
        command(
            [
                source / "dependencies/build-ios-network.sh",
                "--platform",
                "ios",
                "--prefix",
                network_prefix,
                "--verify-only",
            ],
            env=environment,
            capture=True,
        )
        network_report = {"prefix": str(network_prefix), "reused_existing": True}
    else:
        network_report = ensure_ios_network(source, work, jobs, environment)
    report["dependencies"]["ios_network"] = network_report
    if stop_after == "network":
        return finish_partial(stop_after)

    if not kernel_reused:
        objcopy = Path(environment["UML_KERNEL_OBJCOPY"])
        report["kernel"] = build_kernel_artifact(
            source, work, jobs, objcopy, environment
        )
    if stop_after == "kernel":
        return finish_partial(stop_after)

    runtime_work = work / "sources/kernarium-image-boot-only"
    runtime_framework = (
        runtime_work
        / ".build/kernarium-runtime-ios-device/Kernarium/Runtime"
        / f"{RUNTIME_FRAMEWORK}.framework"
    )
    runtime_dSYM = Path(f"{runtime_framework}.dSYM")
    assert "kernel" in report
    with patched_source(source, work) as (patched, verified_patch_sha):
        if verified_patch_sha != patch_sha:
            raise BuildError("image-boot-only patch changed during the build")
        command(
            [
                "cmake",
                "--preset",
                "kernarium-ios-device",
                "-DUML_KERNARIUM_IMAGE_BOOT_ONLY=ON",
                f"-DUML_MAINLINE_618_KERNEL_ARTIFACT_DIR={report['kernel']['directory']}",
                f"-DUML_APPLE_GPU_DEPENDENCY_PREFIX={gpu_prefix}",
                f"-DUML_IOS_NETWORK_DEPENDENCY_PREFIX={network_prefix}",
            ],
            cwd=patched,
            env=environment,
        )
        command(
            [
                "cmake",
                "--build",
                "--preset",
                "kernarium-ios-device",
                "--parallel",
                str(jobs),
            ],
            cwd=patched,
            env=environment,
        )
        slice_path, framework_report, _ = stage_and_publish(
            source,
            work,
            output_dir,
            patched
            / ".build/kernarium-runtime-ios-device/Kernarium/Runtime"
            / f"{RUNTIME_FRAMEWORK}.framework",
            patched
            / ".build/kernarium-runtime-ios-device/Kernarium/Runtime"
            / f"{RUNTIME_FRAMEWORK}.framework.dSYM",
            gpu_prefix,
            report["kernel"],
            environment,
        )
    report["output"]["slice"] = str(slice_path)
    report["complete"] = True
    report["frameworks"] = framework_report["frameworks"]
    report["framework_binaries"] = framework_report["framework_binaries"]
    report["runtime"] = framework_report["runtime"]
    report["checks"] = framework_report["checks"]
    write_json_atomic(receipt, report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="exact pinned Kernarium checkout")
    parser.add_argument(
        "--work",
        type=Path,
        default=Path("build/kernarium-ios-framework"),
        help="build workspace outside the pinned checkout",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("build/kernarium-ios-framework/package"),
        help="package root; the published slice is OUTPUT_DIR/ios-arm64",
    )
    parser.add_argument(
        "--receipt",
        type=Path,
        default=Path("build/kernarium-ios-framework/receipt.json"),
    )
    parser.add_argument(
        "--kernel-artifact",
        type=Path,
        help="reuse an already published accepted kernel artifact directory",
    )
    parser.add_argument(
        "--apple-gpu-prefix",
        type=Path,
        help="reuse an already verified iOS device Apple GPU prefix",
    )
    parser.add_argument(
        "--ios-network-prefix",
        type=Path,
        help="reuse an already verified iOS device network prefix",
    )
    parser.add_argument(
        "--host-tools-prefix",
        type=Path,
        help="reuse an already verified kernel host-tools prefix",
    )
    parser.add_argument("--jobs", type=int, default=DEFAULT_JOBS)
    parser.add_argument("--min-free-gb", type=float, default=DEFAULT_MIN_FREE_GIB)
    parser.add_argument("--stop-after", choices=STAGES, default="framework")
    args = parser.parse_args(argv)
    try:
        report = build(
            args.source,
            args.work,
            args.output_dir,
            args.receipt,
            kernel_artifact=args.kernel_artifact,
            apple_gpu_prefix=args.apple_gpu_prefix,
            ios_network_prefix=args.ios_network_prefix,
            host_tools_prefix=args.host_tools_prefix,
            jobs=args.jobs,
            min_free_gb=args.min_free_gb,
            stop_after=args.stop_after,
        )
    except (BuildError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"kernarium_ios_framework_build.py: error: {error}", file=sys.stderr)
        return 1
    if report.get("complete"):
        print(
            f"packaged Kernarium image-boot-only iOS slice: {report['output']['slice']}"
        )
        for name, info in report["framework_binaries"].items():
            print(f"  {name}: {info['binary_sha256']}")
    else:
        print(f"stopped after {report.get('stopped_after')}; receipt: {args.receipt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
