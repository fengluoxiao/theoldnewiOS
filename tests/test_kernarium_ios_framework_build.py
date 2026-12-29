#!/usr/bin/env python3
"""Focused contracts for the pinned image-boot-only Kernarium framework builder."""

from __future__ import annotations

from collections import namedtuple
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import shutil
import struct
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/firmware/kernarium_ios_framework_build.py"
WORKFLOW = ROOT / ".github/workflows/firmware-public-package.yml"
SPEC = importlib.util.spec_from_file_location("kernarium_ios_framework_build", SCRIPT)
builder = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(builder)


DEFAULT_UUID = bytes.fromhex("00112233445566778899aabbccddeeff")
SECOND_UUID = bytes.fromhex("ffeeddccbbaa99887766554433221100")
API_VERSION = 65
KERNEL_BYTES = b"\x7fELF\x02\x01\x01" + b"accepted-vmlinux" * 20
PRIVACY = plistlib.dumps(
    {
        "NSPrivacyTracking": False,
        "NSPrivacyTrackingDomains": [],
        "NSPrivacyCollectedDataTypes": [],
        "NSPrivacyAccessedAPITypes": [],
    }
)


def _pad_size(size: int) -> int:
    return (size + 7) & ~7


def _dylib_name_size(name: str) -> int:
    return _pad_size(24 + len(name.encode("utf-8")) + 1)


def _dylib_command(kind: int, name: str) -> bytes:
    encoded = name.encode("utf-8") + b"\0"
    size = _pad_size(24 + len(encoded))
    body = struct.pack("<IIIIII", kind, size, 24, 0, 0x10000, 0x10000) + encoded
    return body + b"\0" * (size - len(body))


def _rpath_size(path: str) -> int:
    return _pad_size(12 + len(path.encode("utf-8")) + 1)


def _rpath_command(path: str) -> bytes:
    encoded = path.encode("utf-8") + b"\0"
    size = _pad_size(12 + len(encoded))
    body = struct.pack("<III", 0x8000001C, size, 12) + encoded
    return body + b"\0" * (size - len(body))


def _signature_blob() -> bytes:
    blob = struct.pack(">II", 0xFADE0C02, 8)
    return struct.pack(">IIIII", 0xFADE0CC0, 28, 1, 0, 20) + blob


def build_macho(
    *,
    filetype: int,
    uuid: bytes = DEFAULT_UUID,
    sections: list[tuple[str, str, bytes]] | None = None,
    exports: list[str] | tuple[str, ...] = (),
    symbols: list[str] | tuple[str, ...] = (),
    dependencies: list[str] | tuple[str, ...] = (),
    rpaths: list[str] | tuple[str, ...] = (),
    id_name: str | None = None,
    signed: bool = False,
    build_version: tuple[int, int, int] | None = None,
) -> bytes:
    sections = sections or []
    grouped: dict[str, list[tuple[str, bytes]]] = {}
    for segment, name, payload in sections:
        grouped.setdefault(segment, []).append((name, payload))

    symbol_entries = [(name, True) for name in exports] + [
        (name, False) for name in symbols if name not in exports
    ]
    segment_sizes = [72 + 80 * len(entries) for entries in grouped.values()]
    id_sizes = [_dylib_name_size(id_name)] if id_name is not None else []
    dependency_sizes = [_dylib_name_size(name) for name in dependencies]
    rpath_sizes = [_rpath_size(path) for path in rpaths]
    build_size = 24 if build_version is not None else 0
    symtab_size = 24 if symbol_entries else 0
    signature_command_size = 16 if signed else 0
    command_total = (
        sum(segment_sizes)
        + sum(id_sizes)
        + sum(dependency_sizes)
        + sum(rpath_sizes)
        + build_size
        + 24
        + symtab_size
        + signature_command_size
    )
    data_start = 32 + command_total
    payload = bytearray()
    section_layout: list[list[tuple[str, int, int]]] = []
    for segment, entries in grouped.items():
        segment_layout = []
        for name, content in entries:
            offset = data_start + len(payload)
            payload += content
            segment_layout.append((name, offset, len(content)))
        section_layout.append(segment_layout)

    symbol_bytes = bytearray()
    strings = bytearray(b"\0")
    if symbol_entries:
        for index, (name, external) in enumerate(symbol_entries):
            encoded = name.encode("utf-8") + b"\0"
            name_offset = len(strings)
            strings += encoded
            symbol_type = 0x0F if external else 0x0E
            symbol_bytes += struct.pack(
                "<IBBHQ", name_offset, symbol_type, 1, 0, 0x1000 + index * 16
            )
    symbol_offset = data_start + len(payload)
    string_offset = symbol_offset + len(symbol_bytes)
    payload += symbol_bytes
    payload += strings
    code_signature = _signature_blob() if signed else b""
    signature_offset = data_start + len(payload)
    payload += code_signature

    commands = bytearray()
    for (segment, entries), layout in zip(grouped.items(), section_layout):
        segment_bytes = segment.encode("utf-8")[:16].ljust(16, b"\0")
        command = bytearray(
            struct.pack(
                "<II16sQQQQiiII",
                builder.LC_SEGMENT_64,
                72 + 80 * len(entries),
                segment_bytes,
                0x1000,
                0x1000 + len(payload),
                data_start,
                sum(size for _, _, size in layout),
                7,
                5,
                len(entries),
                0,
            )
        )
        for name, offset, size in layout:
            command += struct.pack(
                "<16s16sQQIIIIIIII",
                name.encode("utf-8")[:16].ljust(16, b"\0"),
                segment_bytes,
                0x1000 + offset,
                size,
                offset,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
            )
        commands += command
    if build_version is not None:
        platform, minimum, sdk = build_version
        commands += struct.pack(
            "<IIIIII", builder.LC_BUILD_VERSION, 24, platform, minimum, sdk, 0
        )
    commands += struct.pack("<II16s", builder.LC_UUID, 24, uuid)
    if id_name is not None:
        commands += _dylib_command(builder.LC_ID_DYLIB, id_name)
    for dependency in dependencies:
        commands += _dylib_command(builder.LC_LOAD_DYLIB, dependency)
    for path in rpaths:
        commands += _rpath_command(path)
    if symbol_entries:
        commands += struct.pack(
            "<IIIIII",
            builder.LC_SYMTAB,
            24,
            symbol_offset,
            len(symbol_entries),
            string_offset,
            len(strings),
        )
    if signed:
        commands += struct.pack(
            "<IIII",
            builder.LC_CODE_SIGNATURE,
            16,
            signature_offset,
            len(code_signature),
        )
    assert len(commands) == command_total
    command_count = (
        len(grouped)
        + (1 if build_version is not None else 0)
        + 1
        + (1 if id_name is not None else 0)
        + len(dependencies)
        + len(rpaths)
        + (1 if symbol_entries else 0)
        + (1 if signed else 0)
    )
    header = struct.pack(
        "<8I",
        0xFEEDFACF,
        builder.CPU_TYPE_ARM64,
        0,
        filetype,
        command_count,
        command_total,
        0x20000,
        0,
    )
    return header + bytes(commands) + bytes(payload)


def make_source(root: Path, api_version: int = API_VERSION) -> Path:
    source = root / "source"
    runtime = source / "Kernarium/Runtime"
    manifests = source / "Kernarium/PrivacyManifests"
    runtime.mkdir(parents=True)
    manifests.mkdir(parents=True)
    (runtime / "KernariumRuntime.h").write_text(
        f"#define KERNARIUM_RUNTIME_API_VERSION {api_version}U\n",
        encoding="utf-8",
    )
    for name in ("KRuntime", *builder.GPU_FRAMEWORKS):
        (manifests / f"{name}.xcprivacy").write_bytes(PRIVACY)
    return source


def write_framework(
    framework: Path,
    name: str,
    binary: bytes,
    identifier: str,
    *,
    short_version: str = "1.0",
    bundle_version: str = "1",
    minimum_os: str = "26.0",
    privacy: bytes = PRIVACY,
) -> None:
    framework.mkdir(parents=True)
    (framework / name).write_bytes(binary)
    (framework / "Info.plist").write_bytes(
        plistlib.dumps(
            {
                "CFBundleExecutable": name,
                "CFBundleIdentifier": identifier,
                "CFBundleName": name,
                "CFBundleShortVersionString": short_version,
                "CFBundleVersion": bundle_version,
                "MinimumOSVersion": minimum_os,
            }
        )
    )
    (framework / "PrivacyInfo.xcprivacy").write_bytes(privacy)


def write_dsym(dsym: Path, name: str, dwarf: bytes) -> None:
    dwarf_path = dsym / "Contents/Resources/DWARF" / name
    dwarf_path.parent.mkdir(parents=True, exist_ok=True)
    dwarf_path.write_bytes(dwarf)


def create_runtime_fixture(
    root: Path,
    *,
    source: Path | None = None,
    kernel_bytes: bytes = KERNEL_BYTES,
    exports: tuple[str, ...] | list[str] = builder.REQUIRED_RUNTIME_EXPORTS,
    symbols: tuple[str, ...] | list[str] = (),
    dependencies: tuple[str, ...] | list[str] = builder.REQUIRED_RUNTIME_DEPENDENCIES,
    rpaths: tuple[str, ...] | list[str] = ("@loader_path/..",),
    id_name: str | None = "@rpath/KRuntime_6_18_4K.framework/KRuntime_6_18_4K",
    signed: bool = True,
    boot_base: bool = False,
    boot_init: bool = False,
    include_kernel_section: bool = True,
    extra_markers: bytes = b"",
    kernel_markers: bytes = b"",
    stamp: int = API_VERSION,
    binary_uuid: bytes = DEFAULT_UUID,
    dsym_uuid: bytes | None = None,
    dsym_marker: bool = True,
    dsym_debug_info: bool = True,
    dsym_kernel: bool = True,
    platform: int = 2,
    minimum: int = 26 << 16,
    sdk: int = 27 << 16,
) -> dict[str, object]:
    source = source or make_source(root)
    vmlinux = root / "vmlinux"
    vmlinux.write_bytes(kernel_bytes)
    sections = [("__TEXT", "__cstring", f"kernarium-runtime-api-version={stamp}U\0".encode() + extra_markers)]
    if include_kernel_section:
        sections.append((builder.KERNEL_SECTION[0], builder.KERNEL_SECTION[1], kernel_bytes + kernel_markers))
    if boot_base:
        sections.append(("__TEXT", "__uml_boot_base", b"boot-base"))
    if boot_init:
        sections.append(("__TEXT", "__uml_boot_init", b"boot-init"))
    binary = build_macho(
        filetype=builder.MH_DYLIB,
        uuid=binary_uuid,
        sections=sections,
        exports=exports,
        symbols=symbols,
        dependencies=dependencies,
        rpaths=rpaths,
        id_name=id_name,
        signed=signed,
        build_version=(platform, minimum, sdk),
    )
    framework = root / "frameworks" / f"{builder.RUNTIME_FRAMEWORK}.framework"
    write_framework(
        framework,
        builder.RUNTIME_FRAMEWORK,
        binary,
        "com.imxieyi.KRuntime-6-18-4K",
        short_version="6.18",
        bundle_version=str(API_VERSION),
    )
    dsym_sections = []
    if dsym_debug_info:
        dsym_sections.append(("__DWARF", "__debug_info", b"debug-info" * 8))
    if dsym_kernel:
        dsym_sections.append(
            (builder.KERNEL_SECTION[0], builder.KERNEL_SECTION[1], b"\0" * len(kernel_bytes))
        )
    dwarf = build_macho(
        filetype=builder.MH_DSYM,
        uuid=dsym_uuid or binary_uuid,
        sections=dsym_sections,
        symbols=("___uml_kernel_symbols", "_kernel_function") if dsym_marker else (),
    )
    dsym = root / "frameworks" / f"{builder.RUNTIME_FRAMEWORK}.framework.dSYM"
    write_dsym(dsym, builder.RUNTIME_FRAMEWORK, dwarf)
    return {
        "source": source,
        "kernel": vmlinux,
        "framework": framework,
        "binary": framework / builder.RUNTIME_FRAMEWORK,
        "dsym": dsym,
    }


def create_gpu_fixture(
    prefix: Path,
    source: Path,
    name: str,
    *,
    exports: tuple[str, ...] | list[str] = ("_vkGetInstanceProcAddr",),
    dependencies: tuple[str, ...] | list[str] = (),
    id_name: str | None = None,
    signed: bool = True,
    extra_markers: bytes = b"",
    extra_sections: tuple[tuple[str, str, bytes], ...] = (),
    binary_uuid: bytes = DEFAULT_UUID,
    dsym_uuid: bytes | None = None,
    dsym_marker: bool = False,
    dsym_debug_info: bool = True,
    platform: int = 2,
    minimum: int = 26 << 16,
    sdk: int = 27 << 16,
    privacy: bytes | None = None,
    identifier: str | None = None,
) -> dict[str, Path]:
    install_name = id_name or f"@rpath/{name}.framework/{name}"
    sections = [("__TEXT", "__cstring", b"gpu-provider\0" + extra_markers), *extra_sections]
    binary = build_macho(
        filetype=builder.MH_DYLIB,
        uuid=binary_uuid,
        sections=sections,
        exports=exports,
        dependencies=dependencies,
        rpaths=(),
        id_name=install_name,
        signed=signed,
        build_version=(platform, minimum, sdk),
    )
    framework = prefix / "Frameworks" / f"{name}.framework"
    write_framework(
        framework,
        name,
        binary,
        identifier or builder.GPU_BUNDLE_IDENTIFIERS[name],
        short_version="25.0.0",
        bundle_version="1",
        privacy=privacy or PRIVACY,
    )
    dsym_sections = [("__DWARF", "__debug_info", b"gpu-debug-info" * 4)] if dsym_debug_info else []
    dwarf = build_macho(
        filetype=builder.MH_DSYM,
        uuid=dsym_uuid or binary_uuid,
        sections=dsym_sections,
        symbols=("___uml_kernel_symbols",) if dsym_marker else (),
    )
    dsym = prefix / "dSYMs" / f"{name}.framework.dSYM"
    write_dsym(dsym, name, dwarf)
    return {
        "framework": framework,
        "binary": framework / name,
        "dsym": dsym,
    }


def write_required_source_files(source: Path) -> None:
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
    for relative in required:
        path = source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture\n", encoding="utf-8")


def make_descriptor(source: Path) -> Path:
    path = source / builder.KERNEL_DESCRIPTOR_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(
            f"{key}='{value}'\n" for key, value in builder.EXPECTED_KERNEL_DESCRIPTOR.items()
        ),
        encoding="utf-8",
    )
    return path


def make_kernel_artifact(root: Path, source: Path | None = None) -> Path:
    if source is not None:
        make_descriptor(source)
    artifact = root / builder.KERNEL_DIRECTORY_NAME
    kernel = artifact / "kernel"
    kernel.mkdir(parents=True)
    (kernel / "vmlinux").write_bytes(KERNEL_BYTES)
    (artifact / "kernel-artifact.json").write_text(
        json.dumps(
            {
                "release_id": builder.KERNEL_RELEASE_ID,
                "directory_name": builder.KERNEL_DIRECTORY_NAME,
                "family": builder.KERNEL_FAMILY,
                "slice": builder.KERNEL_SLICE,
                "page_size": builder.KERNEL_PAGE_SIZE,
                "release": "6.18.67-gf07bcda6a67",
                "abi": {"version": 30, "fingerprint": "0xaa85df28ff16d6b5"},
                "source": {
                    "final_tree": builder.EXPECTED_KERNEL_DESCRIPTOR[
                        "UML_KERNEL_ARTIFACT_FINAL_TREE"
                    ]
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return artifact


def complete_kernel_report(artifact: Path) -> dict[str, object]:
    kernel = artifact / "kernel/vmlinux"
    manifest = artifact / "kernel-artifact.json"
    return {
        "release_id": builder.KERNEL_RELEASE_ID,
        "directory_name": builder.KERNEL_DIRECTORY_NAME,
        "directory": str(artifact),
        "manifest": str(manifest),
        "manifest_sha256": builder.sha256_file(manifest),
        "vmlinux": str(kernel),
        "vmlinux_sha256": builder.sha256_file(kernel),
        "vmlinux_size_bytes": kernel.stat().st_size,
        "family": builder.KERNEL_FAMILY,
        "slice": builder.KERNEL_SLICE,
        "page_size": builder.KERNEL_PAGE_SIZE,
    }


def framework_result(artifact: Path, slice_path: Path) -> tuple[Path, dict[str, object], dict[str, object]]:
    frameworks: dict[str, object] = {}
    binaries: dict[str, object] = {}
    for name in builder.PACKAGED_FRAMEWORKS:
        framework = slice_path / f"{name}.framework"
        binary = framework / name
        dsym = slice_path / "dSYMs" / f"{name}.framework.dSYM"
        dwarf = dsym / "Contents/Resources/DWARF" / name
        frameworks[name] = {
            "path": str(framework),
            "binary_path": str(binary),
            "binary_sha256": builder.sha256_file(binary),
            "dSYM_path": str(dsym),
            "dSYM_dwarf_sha256": builder.sha256_file(dwarf),
        }
        binaries[name] = {
            "framework": framework.name,
            "path": str(binary),
            "binary_sha256": builder.sha256_file(binary),
            "size_bytes": binary.stat().st_size,
        }
    return (
        slice_path,
        {
            "slice": str(slice_path),
            "frameworks": frameworks,
            "framework_binaries": binaries,
            "checks": {"fixture": {"passed": True}},
            "runtime": {"image_boot_only": True},
        },
        {"checks": {"fixture": {"passed": True}}, "runtime": {"image_boot_only": True}},
    )


class PatchAndPolicyTests(unittest.TestCase):
    def test_workflow_uses_homebrew_grammar_tools_for_kernarium(self) -> None:
        text = WORKFLOW.read_text(encoding="utf-8")
        build_step = text.split(
            "- name: Build pinned Kernarium iOS device frameworks", 1
        )[1].split("- name:", 1)[0]
        self.assertIn(
            'export PATH="$(brew --prefix bison)/bin:$(brew --prefix flex)/bin:$PATH"',
            build_step,
        )
        self.assertIn("command -v bison", build_step)
        self.assertIn("bison --version | head -n 1", build_step)
        self.assertIn(
            "git -C \"$temporary_cache\" remote add origin",
            build_step,
        )
        self.assertIn(
            "https://git.savannah.gnu.org/git/gawk.git",
            build_step,
        )
        self.assertIn(
            "https://github.com/GitMirroring/gawk.git",
            build_step,
        )
        self.assertIn(
            "fbf218a5c15705b108d38a78804f2fe52175e6c7",
            build_step,
        )
        self.assertNotIn(".insteadOf", build_step)
        self.assertIn(
            "- name: Build static AArch64 Linux guest inputs",
            text,
        )
        self.assertNotIn("sdkmanager", text)
        self.assertNotIn("setup-java", text)
        self.assertNotIn("ANDROID_HOME", text)
        self.assertNotIn("ANDROID_SDK_ROOT", text)
        self.assertNotIn("ANDROID_NDK_ROOT", text)
        self.assertNotIn("aarch64-linux-android", text)
        self.assertIn("lld", text)
        self.assertIn("-DCMAKE_LINK_DEPENDS_USE_LINKER=OFF", text)
        self.assertIn('"$HOME/Library/Android"', text)
        self.assertIn('"$GITHUB_WORKSPACE/.zig-cache"', text)
        self.assertIn('"Java_Temurin-Hotspot_jdk"', text)

    def test_patch_is_exact_and_removes_regular_boot_base(self) -> None:
        patch_bytes = builder.PATCH.read_bytes()
        self.assertEqual(hashlib.sha256(patch_bytes).hexdigest(), builder.PATCH_SHA256)
        self.assertEqual(builder.verify_patch(), builder.PATCH_SHA256)
        text = patch_bytes.decode("utf-8")
        paths = [
            line.split(" b/", 1)[1]
            for line in text.splitlines()
            if line.startswith("diff --git a/")
        ]
        self.assertEqual(set(paths), builder.PATCH_CHANGED_FILES)
        self.assertIn("+option(\n+    UML_KERNARIUM_IMAGE_BOOT_ONLY", text)
        self.assertIn(
            "+if(NOT KERNARIUM_RUNTIME_ANDROID_GUEST AND NOT UML_KERNARIUM_IMAGE_BOOT_ONLY)",
            text,
        )
        self.assertIn("+inline constexpr unsigned linuxRuntimeShapes = imageShape;", text)
        self.assertIn("+kernarium_runtime_image_boot_only(void)", text)
        self.assertIn(
            "-#if !KERNARIUM_RUNTIME_ANDROID_GUEST\n"
            "+#if !KERNARIUM_RUNTIME_ANDROID_GUEST && !KERNARIUM_RUNTIME_IMAGE_BOOT_ONLY\n"
            " std::string fbconFontArgument",
            text,
        )
        self.assertIn(
            '+        if key == "UML_KERNEL_ARTIFACT_RELEASE":\n+            continue',
            text,
        )
        self.assertIn("extern \"C\" const kernarium_runtime_api* kernarium_runtime_get_api_v28(void)", text)
        self.assertIn(
            "+MESA_TOOL_PATH=\"$(dirname -- \"$PYTHON\"):$(dirname -- \"$MESON\"):"
            "$(dirname -- \"$NINJA\"):$(dirname -- \"$BISON\"):$(dirname -- \"$FLEX\"):"
            "$APPLE_GPU_TOOL_PATH\"",
            text,
        )
        self.assertIn(
            "+            throw std::runtime_error(\n"
            "+                \"this runtime boots only an image request\");",
            text,
        )
        self.assertNotIn("+            arguments.emplace_back(request_.initrdArgument);", text)

    def test_signature_policy_matches_idroid_metadata_only_skip(self) -> None:
        self.assertEqual(
            builder.signature_policy_report(),
            {
                "guest_signature_verification": False,
                "apple_boot_authorization_required": False,
                "signature_policy": "skipped-idroid-parity",
                "guest_execution_proven": False,
            },
        )
        with mock.patch.dict(
            builder.LOCK["ios_userspace"]["guest"],
            {"guest_signature_verification": True},
            clear=False,
        ):
            with self.assertRaisesRegex(builder.BuildError, "metadata-only signature policy"):
                builder.signature_policy_report()

    def test_source_lock_is_exactly_pinned(self) -> None:
        self.assertEqual(builder.SOURCE_COMMIT, "68f954512524ad797966eaffb8b9eb6517384f74")
        self.assertEqual(builder.SOURCE_REPOSITORY, "https://github.com/imxieyi/Kernarium.git")
        self.assertEqual(builder.RUNTIME_FRAMEWORK, "KRuntime_6_18_4K")
        self.assertEqual(
            builder.GPU_FRAMEWORKS, ("MesaEGL", "MesaGallium", "KosmicKrisp")
        )

    def test_kernel_descriptor_is_exact(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary)
            make_descriptor(source)
            self.assertEqual(
                builder.load_kernel_descriptor(source),
                builder.EXPECTED_KERNEL_DESCRIPTOR,
            )
            descriptor = source / builder.KERNEL_DESCRIPTOR_REL
            descriptor.write_text(
                descriptor.read_text(encoding="utf-8").replace(
                    builder.KERNEL_RELEASE_ID, "wrong-release"
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(builder.BuildError, "descriptor differs"):
                builder.load_kernel_descriptor(source)


class SourceAndHostTests(unittest.TestCase):
    def test_verify_source_accepts_clean_exact_pin(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            write_required_source_files(source)
            calls: list[list[str | Path]] = []

            def fake_command(args, **kwargs):
                calls.append(list(args))
                if list(args)[3] == "rev-parse":
                    return builder.SOURCE_COMMIT + "\n"
                if list(args)[3] == "status":
                    return ""
                raise AssertionError(args)

            with mock.patch.object(builder, "command", side_effect=fake_command):
                self.assertEqual(builder.verify_source(source), builder.SOURCE_COMMIT)
            self.assertEqual(len(calls), 2)
            self.assertIn("--untracked-files=no", calls[1])

    def test_verify_source_rejects_wrong_commit_and_dirty_checkout(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source"
            write_required_source_files(source)
            with mock.patch.object(builder, "command", return_value="0" * 40 + "\n"):
                with self.assertRaisesRegex(builder.BuildError, "pin mismatch"):
                    builder.verify_source(source)

            def fake_command(args, **kwargs):
                if list(args)[3] == "rev-parse":
                    return builder.SOURCE_COMMIT + "\n"
                return " M Kernarium/Runtime/CMakeLists.txt\n"

            with mock.patch.object(builder, "command", side_effect=fake_command):
                with self.assertRaisesRegex(builder.BuildError, "modified tracked files"):
                    builder.verify_source(source)

    def test_patched_source_applies_only_reviewed_files_and_cleans_up(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            work = root / "work"
            source.mkdir()
            calls: list[list[str | Path]] = []

            def fake_command(args, **kwargs):
                args = list(args)
                calls.append(args)
                action = args[3]
                if action == "worktree" and args[4] == "add":
                    Path(args[6]).mkdir(parents=True)
                elif action == "diff":
                    return "\n".join(sorted(builder.PATCH_CHANGED_FILES)) + "\n"
                elif action == "worktree" and args[4] == "remove":
                    shutil.rmtree(Path(args[6]), ignore_errors=True)
                return ""

            with mock.patch.object(builder, "command", side_effect=fake_command):
                with builder.patched_source(source, work) as (destination, patch_sha):
                    self.assertEqual(patch_sha, builder.PATCH_SHA256)
                    self.assertEqual(destination, work / "sources/kernarium-image-boot-only")
                    self.assertTrue(destination.is_dir())
            self.assertFalse((work / "sources/kernarium-image-boot-only").exists())
            actions = [(args[3], args[4] if len(args) > 4 else "") for args in calls]
            self.assertEqual(
                actions,
                [
                    ("worktree", "add"),
                    ("apply", "--check"),
                    ("apply", builder.PATCH),
                    ("diff", "--name-only"),
                    ("worktree", "remove"),
                ],
            )

    def test_patched_source_rejects_unexpected_patch_surface_and_cleans_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            work = root / "work"
            source.mkdir()
            removed: list[Path] = []

            def fake_command(args, **kwargs):
                args = list(args)
                if args[3] == "worktree" and args[4] == "add":
                    Path(args[6]).mkdir(parents=True)
                elif args[3] == "diff":
                    return "Kernarium/Runtime/CMakeLists.txt\nUnexpected.cpp\n"
                elif args[3] == "worktree" and args[4] == "remove":
                    removed.append(Path(args[6]))
                    shutil.rmtree(Path(args[6]), ignore_errors=True)
                return ""

            with mock.patch.object(builder, "command", side_effect=fake_command):
                with self.assertRaisesRegex(builder.BuildError, "outside the reviewed"):
                    with builder.patched_source(source, work):
                        self.fail("unexpected yield")
            self.assertEqual(removed, [work / "sources/kernarium-image-boot-only"])

    def test_validate_host_requires_apple_silicon_xcode27_sdk_and_tools(self) -> None:
        with mock.patch.object(builder.platform, "system", return_value="Darwin"), \
                mock.patch.object(builder.platform, "machine", return_value="arm64"), \
                mock.patch.object(builder.shutil, "which", return_value="/usr/bin/tool"), \
                mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch.object(
                builder,
                "command",
                side_effect=lambda args, **kwargs: (
                    "Xcode 27.0\nBuild version 17A1\n"
                    if list(args)[0] == "xcodebuild"
                    else "27.2\n"
                ),
            ):
                report = builder.validate_host()
            self.assertEqual(report["xcode"], "Xcode 27.0")
            self.assertEqual(report["iphoneos_sdk"], "27.2")

            with mock.patch.object(builder.platform, "system", return_value="Linux"):
                with self.assertRaisesRegex(builder.BuildError, "Apple Silicon macOS"):
                    builder.validate_host()

            with mock.patch.object(
                builder,
                "command",
                side_effect=lambda args, **kwargs: (
                    "Xcode 16.4\n" if list(args)[0] == "xcodebuild" else "27.2\n"
                ),
            ):
                with self.assertRaisesRegex(builder.BuildError, "Xcode 27"):
                    builder.validate_host()

            def which(tool: str) -> str | None:
                return None if tool == "ninja" else "/usr/bin/tool"

            with mock.patch.object(builder.shutil, "which", side_effect=which), \
                    mock.patch.object(
                        builder, "command", side_effect=lambda args, **kwargs: "Xcode 27.1\n" if list(args)[0] == "xcodebuild" else "27.2\n"
                    ):
                with self.assertRaisesRegex(builder.BuildError, "ninja"):
                    builder.validate_host()

    def test_kernel_compiler_probe_rejects_lacks_counted_by_support(self) -> None:
        def fake_command(args, **kwargs):
            tool = str(args[0])
            if tool == "xcodebuild":
                return "Xcode 27.1\n"
            if tool == "xcrun":
                return "27.2\n"
            if tool == "clang":
                raise builder.BuildError("probe compile failed")
            raise AssertionError(args)

        with mock.patch.object(builder.platform, "system", return_value="Darwin"), \
                mock.patch.object(builder.platform, "machine", return_value="arm64"), \
                mock.patch.object(builder.shutil, "which", return_value="/usr/bin/tool"), \
                mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(builder, "command", side_effect=fake_command):
            with self.assertRaisesRegex(builder.BuildError, "__counted_by"):
                builder.validate_host()

        observed: list[list[str | Path]] = []

        def fake_compile(args, **kwargs):
            observed.append(list(args))
            self.assertEqual(kwargs, {"capture": True})
            probe = Path(args[5])
            output = Path(args[7])
            self.assertTrue(probe.is_file())
            self.assertEqual(output.name, "counted_by.o")
            self.assertIn(
                "__builtin_types_compatible_p",
                probe.read_text(encoding="utf-8"),
            )
            return ""

        with mock.patch.object(builder, "command", side_effect=fake_compile):
            builder.validate_kernel_compiler("llvm-clang")
        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0][0], "llvm-clang")

    def test_disk_check_runs_before_work_and_output_paths_stay_outside_source(self) -> None:
        usage = namedtuple("usage", ["total", "used", "free"])
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            future = root / "not-yet" / "work"
            with mock.patch.object(
                builder.shutil, "disk_usage", return_value=usage(100, 40, 60 * 1024 ** 3)
            ):
                report = builder.check_disk_space(future, 50)
            self.assertEqual(report["required_bytes"], 50 * 1024 ** 3)
            with mock.patch.object(
                builder.shutil, "disk_usage", return_value=usage(100, 70, 30 * 1024 ** 3)
            ):
                with self.assertRaisesRegex(builder.BuildError, "at least 64.0 GiB"):
                    builder.check_disk_space(future, 64)
            with self.assertRaisesRegex(builder.BuildError, "must not be inside"):
                builder.check_output_paths(
                    source,
                    source / ".build",
                    root / "output",
                    root / "receipt.json",
                )


class PinnedCommandTests(unittest.TestCase):
    def test_dependency_builders_materialize_build_and_reuse_verified_prefixes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            work = root / "work"
            source.mkdir()
            environment = {"EXISTING": "value"}

            calls: list[tuple[list[str], dict[str, object]]] = []

            def fake_command(args, **kwargs):
                calls.append(([str(arg) for arg in args], dict(kwargs)))
                return ""

            with mock.patch.object(builder, "command", side_effect=fake_command):
                host = builder.ensure_host_tools(source, work, 9, environment)
                gpu = builder.ensure_apple_gpu(source, work, 9, environment)
                network = builder.ensure_ios_network(source, work, 9, environment)

            self.assertFalse(host["reused_existing"])
            self.assertFalse(gpu["reused_existing"])
            self.assertFalse(network["reused_existing"])
            self.assertEqual(len(calls), 7)

            host_calls = calls[:3]
            self.assertEqual(
                host_calls[0][0],
                [
                    str(source / "dependencies/prepare.sh"),
                    "--product",
                    "kernel-host-tools",
                    "--root",
                    str(work / "dependencies/sources"),
                    "--cache",
                    str(work / "dependencies/cache"),
                ],
            )
            self.assertEqual(
                host_calls[1][0],
                [
                    str(source / "dependencies/prepare.sh"),
                    "--archive-manifest",
                    str(source / "dependencies/kernel-host-tools/archives.tsv"),
                    "--cache",
                    str(work / "dependencies/cache"),
                ],
            )
            self.assertEqual(
                host_calls[2][0],
                [
                    str(source / "dependencies/build-kernel-host-tools.sh"),
                    "--source-root",
                    str(work / "dependencies/sources"),
                    "--cache",
                    str(work / "dependencies/cache"),
                    "--output",
                    str(work / "dependencies/kernel-host-tools"),
                    "--work-root",
                    str(work / "dependencies/build/kernel-host-tools"),
                    "--jobs",
                    "9",
                ],
            )
            self.assertEqual(
                host_calls[2][1]["env"]["UML_KERNEL_HOST_TOOLS_PREFIX"],
                str(work / "dependencies/kernel-host-tools"),
            )

            gpu_calls = calls[3:5]
            self.assertEqual(
                gpu_calls[0][0],
                [
                    str(source / "dependencies/prepare.sh"),
                    "--product",
                    "apple-gpu-vulkan-experiment",
                    "--root",
                    str(work / "dependencies/sources"),
                    "--cache",
                    str(work / "dependencies/cache"),
                ],
            )
            self.assertEqual(
                gpu_calls[1][0],
                [
                    str(source / "dependencies/build-apple-gpu.sh"),
                    "--platform",
                    "ios",
                    "--source-root",
                    str(work / "dependencies/sources"),
                    "--prefix",
                    str(work / "dependencies/apple-gpu-ios-device-arm64"),
                    "--work-root",
                    str(work / "dependencies/build/apple-gpu"),
                    "--jobs",
                    "9",
                ],
            )

            network_calls = calls[5:7]
            self.assertEqual(
                network_calls[0][0],
                [
                    str(source / "dependencies/prepare.sh"),
                    "--product",
                    "ios-network",
                    "--root",
                    str(work / "dependencies/sources"),
                    "--cache",
                    str(work / "dependencies/cache"),
                ],
            )
            self.assertEqual(
                network_calls[1][0],
                [
                    str(source / "dependencies/build-ios-network.sh"),
                    "--platform",
                    "ios",
                    "--source-root",
                    str(work / "dependencies/sources"),
                    "--prefix",
                    str(work / "dependencies/ios-network-ios-device-arm64"),
                    "--work-root",
                    str(work / "dependencies/build/ios-network"),
                    "--jobs",
                    "9",
                ],
            )

            (work / "dependencies/kernel-host-tools").mkdir(parents=True)
            (work / "dependencies/apple-gpu-ios-device-arm64").mkdir(parents=True)
            (work / "dependencies/ios-network-ios-device-arm64").mkdir(parents=True)
            reuse_calls: list[list[str]] = []
            with mock.patch.object(
                builder,
                "command",
                side_effect=lambda args, **kwargs: reuse_calls.append(
                    [str(arg) for arg in args]
                )
                or "",
            ):
                host_reused = builder.ensure_host_tools(source, work, 9, environment)
                gpu_reused = builder.ensure_apple_gpu(source, work, 9, environment)
                network_reused = builder.ensure_ios_network(source, work, 9, environment)

            self.assertTrue(host_reused["reused_existing"])
            self.assertTrue(gpu_reused["reused_existing"])
            self.assertTrue(network_reused["reused_existing"])
            self.assertEqual(
                reuse_calls,
                [
                    [
                        str(source / "dependencies/build-kernel-host-tools.sh"),
                        "--verify-only",
                        "--output",
                        str(work / "dependencies/kernel-host-tools"),
                    ],
                    [
                        str(source / "dependencies/build-apple-gpu.sh"),
                        "--platform",
                        "ios",
                        "--prefix",
                        str(work / "dependencies/apple-gpu-ios-device-arm64"),
                        "--verify-only",
                    ],
                    [
                        str(source / "dependencies/build-ios-network.sh"),
                        "--platform",
                        "ios",
                        "--prefix",
                        str(work / "dependencies/ios-network-ios-device-arm64"),
                        "--verify-only",
                    ],
                ],
            )

    def test_dependency_prefix_must_be_a_regular_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            prefix = Path(temporary) / "prefix"
            prefix.write_bytes(b"not a directory")
            with self.assertRaisesRegex(builder.BuildError, "not a directory"):
                builder.ensure_prefix_absent_or_directory(prefix, "fixture")

            with mock.patch.object(
                Path,
                "is_symlink",
                autospec=True,
                side_effect=lambda path: path == prefix,
            ):
                with self.assertRaisesRegex(builder.BuildError, "must not be a symlink"):
                    builder.ensure_prefix_absent_or_directory(prefix, "fixture")

    def test_build_rejects_symlink_output_before_following_it(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            output = root / "output"
            with mock.patch.object(builder, "verify_patch", return_value=builder.PATCH_SHA256), \
                    mock.patch.object(
                        Path,
                        "is_symlink",
                        autospec=True,
                        side_effect=lambda path: path == output,
                    ):
                with self.assertRaisesRegex(builder.BuildError, "output directory must not be a symlink"):
                    builder.build(
                        source,
                        root / "work",
                        output,
                        root / "receipt.json",
                    )

    def test_pinned_checks_run_exact_reviewed_scripts_and_collect_output(self) -> None:
        source = Path("/pinned/source")
        stage = Path("/build/stage")
        environment = {"BUILD_ENV": "yes"}
        runtime_framework = stage / "KRuntime_6_18_4K.framework"
        runtime_binary = runtime_framework / "KRuntime_6_18_4K"
        expected = (
            (
                "runtime_api_version",
                [builder.PYTHON, "-B", source / "scripts/check-runtime-api-version.py", runtime_framework],
            ),
            (
                "host_name_audio_output_absent",
                [
                    builder.PYTHON,
                    "-B",
                    source / "scripts/check-host-name.py",
                    "--absent",
                    "KERNARIUM_AUDIO_OUTPUT",
                    runtime_binary,
                ],
            ),
            (
                "privacy_manifests",
                [builder.PYTHON, "-B", source / "scripts/check-privacy-manifests.py", stage],
            ),
            (
                "software_renderer_absent",
                [
                    builder.PYTHON,
                    "-B",
                    source / "scripts/check-software-renderer.py",
                    "--absent",
                    stage,
                ],
            ),
            (
                "fexcore_absent",
                [builder.PYTHON, "-B", source / "scripts/check-no-fexcore.py", stage],
            ),
            (
                "x86_engine_absent",
                [builder.PYTHON, "-B", source / "scripts/check-no-x86-engine.py", stage],
            ),
            (
                "aot_diagnostics_absent",
                [builder.PYTHON, "-B", source / "scripts/check-no-aot-diagnostics.py", stage],
            ),
        )
        observed: list[list[str | Path]] = []

        def fake_command(args, **kwargs):
            observed.append(list(args))
            self.assertEqual(kwargs, {"env": environment, "capture": True})
            return f"passed {len(observed)}\n"

        with mock.patch.object(builder, "command", side_effect=fake_command):
            report = builder.pinned_checks(source, stage, environment)
        self.assertEqual(
            observed,
            [args for _, args in expected],
        )
        self.assertEqual(
            report,
            {
                name: {"passed": True, "result": f"passed {index}"}
                for index, (name, _) in enumerate(expected, start=1)
            },
        )

    def test_resolve_llvm_objcopy_prefers_explicit_sibling_and_xcrun_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            configured = root / "custom-objcopy"
            configured.write_bytes(b"tool")
            with mock.patch.object(builder.os, "access", return_value=True):
                self.assertEqual(
                    builder.resolve_llvm_objcopy({"UML_KERNEL_OBJCOPY": str(configured)}),
                    configured.resolve(),
                )

            compiler_dir = root / "llvm/bin"
            compiler_dir.mkdir(parents=True)
            compiler = compiler_dir / "clang"
            sibling = compiler_dir / "llvm-objcopy"
            compiler.write_bytes(b"clang")
            sibling.write_bytes(b"objcopy")
            with mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch.object(builder.shutil, "which", side_effect=lambda tool: str(compiler) if tool == "clang" else None), \
                    mock.patch.object(builder.os, "access", return_value=True):
                self.assertEqual(
                    builder.resolve_llvm_objcopy({"UML_KERNEL_CC": "clang"}),
                    sibling.resolve(),
                )

            xcrun_llvm = root / "xcrun-llvm-objcopy"
            xcrun_llvm.write_bytes(b"tool")
            with mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch.object(builder.shutil, "which", return_value=None), \
                    mock.patch.object(builder.os, "access", return_value=True), \
                    mock.patch.object(
                        builder,
                        "run_command",
                        return_value=(0, f"noise\n{xcrun_llvm}\n"),
                    ) as run:
                self.assertEqual(builder.resolve_llvm_objcopy({}), xcrun_llvm.resolve())
            run.assert_called_once_with(
                ["xcrun", "--find", "llvm-objcopy"],
                capture=True,
                env={},
                accept=(0, 1),
            )

            with mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch.object(builder.shutil, "which", return_value=None), \
                    mock.patch.object(builder, "run_command", return_value=(1, "")):
                with self.assertRaisesRegex(builder.BuildError, "install LLVM"):
                    builder.resolve_llvm_objcopy({})


class KernelAndPublicationTests(unittest.TestCase):
    def test_verify_kernel_artifact_uses_pinned_verifier_and_accepts_nested_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = make_source(root)
            artifact = make_kernel_artifact(root, source)
            environment = {"ENV": "value"}
            calls: list[tuple[list[str], dict[str, object]]] = []
            with mock.patch.object(
                builder,
                "command",
                side_effect=lambda args, **kwargs: calls.append(
                    ([str(arg) for arg in args], dict(kwargs))
                )
                or "",
            ):
                report = builder.verify_kernel_artifact(source, root, environment)
            self.assertEqual(report["release_id"], builder.KERNEL_RELEASE_ID)
            self.assertEqual(report["release"], "6.18.67-gf07bcda6a67")
            self.assertEqual(report["directory"], str(artifact.resolve()))
            self.assertEqual(
                report["vmlinux_sha256"],
                builder.sha256_file(artifact / "kernel/vmlinux"),
            )
            self.assertEqual(
                calls[0][0],
                [
                    builder.PYTHON,
                    "-B",
                    str(source / "kernel/common/artifacts/verify-kernel-artifact.py"),
                    "--artifact",
                    str(artifact.resolve()),
                    "--common-root",
                    str(source / "kernel/common"),
                    "--abi-metadata",
                    str(source / "kernel/common/abi/identity.env"),
                    "--compatible",
                    "--expected-family",
                    builder.KERNEL_FAMILY,
                    "--expected-slice",
                    builder.KERNEL_SLICE,
                    "--expected-release-series",
                    builder.KERNEL_RELEASE_SERIES,
                ],
            )
            self.assertEqual(calls[0][1], {"env": environment})

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = make_source(root)
            artifact = make_kernel_artifact(root, source)
            manifest = artifact / "kernel-artifact.json"
            value = json.loads(manifest.read_text(encoding="utf-8"))
            value["family"] = "wrong-family"
            manifest.write_text(json.dumps(value), encoding="utf-8")
            with mock.patch.object(builder, "command"):
                with self.assertRaisesRegex(builder.BuildError, "manifest does not match"):
                    builder.verify_kernel_artifact(source, artifact, {})

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = make_source(root)
            artifact = make_kernel_artifact(root, source)
            manifest = artifact / "kernel-artifact.json"
            value = json.loads(manifest.read_text(encoding="utf-8"))
            value["release"] = "6.18.68-gf07bcda6a67"
            manifest.write_text(json.dumps(value), encoding="utf-8")
            with mock.patch.object(builder, "command"):
                with self.assertRaisesRegex(builder.BuildError, "manifest does not match"):
                    builder.verify_kernel_artifact(source, artifact, {})

    def test_build_kernel_artifact_creates_volume_builds_publishes_and_detaches(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            work = root / "work"
            source.mkdir()
            objcopy = root / "llvm-objcopy"
            objcopy.write_bytes(b"tool")
            config = work / "kernel/source-location.conf"
            mount = work / "kernel/source-volume/mount"
            kernel_source = mount / "linux"
            kernel_binary = work / "kernel/artifacts" / builder.KERNEL_DIRECTORY_NAME
            macos_sdk = root / "MacOSX27.2.sdk"
            macos_sdk.mkdir()
            xcode_clang = root / "XcodeDefault.xctoolchain/bin/clang"
            xcode_clang.parent.mkdir(parents=True)
            xcode_clang.write_bytes(b"tool")
            xcode_tools = {"clang++": root / "XcodeDefault.xctoolchain/bin/clang++",
                           "ld": root / "XcodeDefault.xctoolchain/bin/ld",
                           "ar": root / "XcodeDefault.xctoolchain/bin/ar"}
            for tool in xcode_tools.values():
                tool.write_bytes(b"tool")
            kernel_compiler = root / "llvm/bin/clang"
            kernel_compiler.parent.mkdir(parents=True)
            kernel_compiler.write_bytes(b"tool")
            for tool_name in ("llvm-ar", "llvm-nm"):
                tool = kernel_compiler.parent / tool_name
                tool.write_bytes(b"tool")
                tool.chmod(0o755)
            custom_host_tools = root / "custom-host-tools"
            environment = {
                "EXTERNAL": "kept",
                "PATH": "/opt/homebrew/bin:/usr/bin",
                "UML_KERNEL_CC": str(kernel_compiler),
                "UML_KERNEL_HOST_TOOLS_PREFIX": str(custom_host_tools),
                "UML_KERNEL_CACHE_DIR": str(root / "custom-kernel-cache"),
            }
            observed: list[tuple[list[str], dict[str, object]]] = []

            def fake_command(args, **kwargs):
                rendered = [str(arg) for arg in args]
                observed.append((rendered, dict(kwargs)))
                if rendered == [
                    "diskutil",
                    "image",
                    "attach",
                    "-noMount",
                    str(work / "kernel/mainline-6.18-source.apfs.asif"),
                ]:
                    return "/dev/disk9\n"
                if rendered == ["xcrun", "--sdk", "macosx", "--show-sdk-path"]:
                    return f"{macos_sdk}\n"
                if rendered == ["xcrun", "--sdk", "macosx", "--find", "clang"]:
                    return f"{xcode_clang}\n"
                if rendered[:4] == ["xcrun", "--sdk", "macosx", "--find"]:
                    return f"{xcode_tools[rendered[4]]}\n"
                if rendered[0] == str(source / "kernel/mainline-6.18/scripts/source-location.sh"):
                    self.assertTrue(config.is_file())
                    self.assertEqual(
                        config.read_text(encoding="utf-8"),
                        f"UML_KERNEL_SOURCE_DIR={kernel_source}\n",
                    )
                    self.assertEqual(
                        kwargs["env"]["UML_KERNEL_SOURCE_CONFIG"],
                        str(config),
                    )
                return ""

            verified = {"release_id": builder.KERNEL_RELEASE_ID, "vmlinux": "/accepted/vmlinux"}
            with mock.patch.object(builder, "command", side_effect=fake_command), \
                    mock.patch.object(builder.os.path, "ismount", return_value=False), \
                    mock.patch.object(builder, "verify_kernel_artifact", return_value=verified) as verify:
                report = builder.build_kernel_artifact(
                    source,
                    work,
                    7,
                    objcopy,
                    environment,
                )

            self.assertEqual(report, verified)
            verify.assert_called_once_with(
                source,
                kernel_binary,
                environment,
            )
            self.assertFalse(config.exists())
            image = work / "kernel/mainline-6.18-source.apfs.asif"
            self.assertEqual(
                [args for args, _ in observed],
                [
                    [
                        "diskutil",
                        "image",
                        "create",
                        "blank",
                        "--format",
                        "ASIF",
                        "--size",
                        "32g",
                        "-fs",
                        "None",
                        str(image),
                    ],
                    [
                        "diskutil",
                        "image",
                        "attach",
                        "-noMount",
                        str(image),
                    ],
                    [
                        "/sbin/newfs_apfs",
                        "-e",
                        "-v",
                        "OldNewKernelSource",
                        "/dev/disk9",
                    ],
                    ["hdiutil", "detach", "/dev/disk9"],
                    [
                        "diskutil",
                        "image",
                        "attach",
                        "-nobrowse",
                        "-mountPoint",
                        str(mount),
                        str(image),
                    ],
                    ["xcrun", "--sdk", "macosx", "--show-sdk-path"],
                    ["xcrun", "--sdk", "macosx", "--find", "clang"],
                    ["xcrun", "--sdk", "macosx", "--find", "clang++"],
                    ["xcrun", "--sdk", "macosx", "--find", "ld"],
                    ["xcrun", "--sdk", "macosx", "--find", "ar"],
                    [
                        str(source / "kernel/mainline-6.18/scripts/source-location.sh"),
                        "--config",
                        str(config),
                    ],
                    [
                        str(source / "kernel/mainline-6.18/scripts/prepare-source.sh"),
                        "--slice",
                        "arm64",
                        "--cache",
                        str(root / "custom-kernel-cache"),
                    ],
                    [
                        str(source / "kernel/mainline-6.18/build/build-kernel.sh"),
                        "--slice",
                        "arm64",
                        "--build",
                        str(work / "kernel/build"),
                        "--product",
                        "linux",
                        "--jobs",
                        "7",
                    ],
                    [
                        builder.PYTHON,
                        "-B",
                        str(source / "kernel/mainline-6.18/build/publish-artifact.py"),
                        "--source",
                        str(kernel_source),
                        "--build",
                        str(work / "kernel/build"),
                        "--slice",
                        "arm64",
                        "--product",
                        "linux",
                        "--output-root",
                        str(work / "kernel/artifacts"),
                        "--release-id",
                        builder.KERNEL_RELEASE_ID,
                        "--objcopy",
                        str(objcopy),
                    ],
                    ["hdiutil", "detach", str(mount)],
                ],
            )
            scoped_env = next(
                kwargs["env"]
                for args, kwargs in observed
                if args[0] == str(source / "kernel/mainline-6.18/build/build-kernel.sh")
            )
            self.assertEqual(scoped_env["EXTERNAL"], "kept")
            self.assertEqual(scoped_env["PATH"], environment["PATH"])
            self.assertEqual(scoped_env["SDKROOT"], str(macos_sdk))
            compiler_wrapper = work / "kernel/compiler/darwin-uml-cc"
            self.assertEqual(scoped_env["UML_KERNEL_CC"], str(compiler_wrapper))
            self.assertTrue(compiler_wrapper.is_file())
            wrapper = compiler_wrapper.read_text(encoding="utf-8")
            self.assertIn(str(kernel_compiler), wrapper)
            self.assertIn(str(xcode_clang), wrapper)
            self.assertIn("*chan_user.c)", wrapper)
            self.assertIn("*console_input_probe.cpp)", wrapper)
            self.assertIn("-Wp,-MD,*)", wrapper)
            self.assertEqual(scoped_env["UML_KERNEL_HOST_CC"], str(xcode_clang))
            self.assertEqual(scoped_env["HOSTCXX"], str(xcode_tools["clang++"]))
            self.assertEqual(scoped_env["HOSTLD"], str(xcode_tools["ld"]))
            self.assertEqual(scoped_env["HOSTAR"], str(xcode_tools["ar"]))
            self.assertEqual(
                scoped_env["UML_KERNEL_AR"],
                str(kernel_compiler.parent / "llvm-ar"),
            )
            self.assertEqual(
                scoped_env["UML_KERNEL_NM"],
                str(kernel_compiler.parent / "llvm-nm"),
            )
            self.assertEqual(scoped_env["UML_KERNEL_SOURCE_CONFIG"], str(config))
            self.assertEqual(
                scoped_env["UML_KERNEL_HOST_TOOLS_PREFIX"],
                str(custom_host_tools),
            )
            self.assertEqual(
                scoped_env["UML_KERNEL_CACHE_DIR"],
                str(root / "custom-kernel-cache"),
            )
            attach_call = next(
                kwargs
                for args, kwargs in observed
                if args == ["diskutil", "image", "attach", "-noMount", str(image)]
            )
            self.assertEqual(attach_call, {"capture": True})

    def test_build_kernel_artifact_reuses_existing_pinned_output_and_detaches_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            work = root / "work"
            source.mkdir()
            existing = work / "kernel/artifacts" / builder.KERNEL_DIRECTORY_NAME
            existing.mkdir(parents=True)
            objcopy = root / "objcopy"
            objcopy.write_bytes(b"tool")
            verified = {"release_id": builder.KERNEL_RELEASE_ID}
            with mock.patch.object(builder, "command") as command, \
                    mock.patch.object(builder, "verify_kernel_artifact", return_value=verified) as verify:
                self.assertEqual(
                    builder.build_kernel_artifact(source, work, 4, objcopy, {}),
                    verified,
                )
            command.assert_not_called()
            verify.assert_called_once_with(source, existing, {})

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            work = root / "work"
            source.mkdir()
            objcopy = root / "objcopy"
            objcopy.write_bytes(b"tool")
            config = work / "kernel/source-location.conf"
            mount = work / "kernel/source-volume/mount"
            macos_sdk = root / "MacOSX27.2.sdk"
            macos_sdk.mkdir()
            xcode_clang = root / "XcodeDefault.xctoolchain/bin/clang"
            xcode_clang.parent.mkdir(parents=True)
            xcode_clang.write_bytes(b"tool")
            xcode_tools = {"clang++": root / "XcodeDefault.xctoolchain/bin/clang++",
                           "ld": root / "XcodeDefault.xctoolchain/bin/ld",
                           "ar": root / "XcodeDefault.xctoolchain/bin/ar"}
            for tool in xcode_tools.values():
                tool.write_bytes(b"tool")
            calls: list[list[str]] = []

            def failing_command(args, **kwargs):
                rendered = [str(arg) for arg in args]
                calls.append(rendered)
                if rendered[:4] == ["diskutil", "image", "attach", "-noMount"]:
                    return "/dev/disk9\n"
                if rendered == ["xcrun", "--sdk", "macosx", "--show-sdk-path"]:
                    return f"{macos_sdk}\n"
                if rendered == ["xcrun", "--sdk", "macosx", "--find", "clang"]:
                    return f"{xcode_clang}\n"
                if rendered[:4] == ["xcrun", "--sdk", "macosx", "--find"]:
                    return f"{xcode_tools[rendered[4]]}\n"
                if rendered[0] == str(source / "kernel/mainline-6.18/build/build-kernel.sh"):
                    raise builder.BuildError("kernel build failed")
                return ""

            with mock.patch.object(builder, "command", side_effect=failing_command), \
                    mock.patch.object(builder.os.path, "ismount", return_value=False):
                with self.assertRaisesRegex(builder.BuildError, "kernel build failed"):
                    builder.build_kernel_artifact(source, work, 4, objcopy, {})
            self.assertEqual(calls[-1], ["hdiutil", "detach", str(mount)])
            self.assertFalse(config.exists())

    def test_build_kernel_artifact_does_not_reattach_already_mounted_volume(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            work = root / "work"
            source.mkdir()
            objcopy = root / "objcopy"
            objcopy.write_bytes(b"tool")
            macos_sdk = root / "MacOSX27.2.sdk"
            macos_sdk.mkdir()
            xcode_clang = root / "XcodeDefault.xctoolchain/bin/clang"
            xcode_clang.parent.mkdir(parents=True)
            xcode_clang.write_bytes(b"tool")
            xcode_tools = {"clang++": root / "XcodeDefault.xctoolchain/bin/clang++",
                           "ld": root / "XcodeDefault.xctoolchain/bin/ld",
                           "ar": root / "XcodeDefault.xctoolchain/bin/ar"}
            for tool in xcode_tools.values():
                tool.write_bytes(b"tool")
            calls: list[list[str]] = []

            def record_command(args, **kwargs):
                rendered = [str(arg) for arg in args]
                calls.append(rendered)
                if rendered[:4] == ["diskutil", "image", "attach", "-noMount"]:
                    return "/dev/disk9\n"
                if rendered == ["xcrun", "--sdk", "macosx", "--show-sdk-path"]:
                    return f"{macos_sdk}\n"
                if rendered == ["xcrun", "--sdk", "macosx", "--find", "clang"]:
                    return f"{xcode_clang}\n"
                if rendered[:4] == ["xcrun", "--sdk", "macosx", "--find"]:
                    return f"{xcode_tools[rendered[4]]}\n"
                return ""

            with mock.patch.object(
                builder,
                "command",
                side_effect=record_command,
            ), mock.patch.object(builder.os.path, "ismount", return_value=True), \
                    mock.patch.object(
                        builder,
                        "verify_kernel_artifact",
                        return_value={"release_id": builder.KERNEL_RELEASE_ID},
                    ):
                builder.build_kernel_artifact(source, work, 4, objcopy, {})
            rendered = [" ".join(args) for args in calls]
            self.assertFalse(
                any("image attach -nobrowse -mountPoint" in line for line in rendered)
            )
            self.assertEqual(
                calls[-1],
                ["hdiutil", "detach", str(work / "kernel/source-volume/mount")],
            )

    def test_stage_and_publish_validates_pre_strip_and_post_strip_and_hashes_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = make_source(root)
            fixture = create_runtime_fixture(root, source=source)
            gpu_prefix = root / "gpu"
            for name in builder.GPU_FRAMEWORKS:
                create_gpu_fixture(gpu_prefix, source, name)
            kernel_vmlinux = root / "accepted-vmlinux"
            kernel_vmlinux.write_bytes(KERNEL_BYTES)
            output = root / "output"
            work = root / "work"
            work.mkdir()
            environment = {"ENV": "value"}
            pre_strip_hashes = {
                name: builder.sha256_file(gpu_prefix / "Frameworks" / f"{name}.framework" / name)
                for name in builder.GPU_FRAMEWORKS
            }
            pre_strip_hashes[builder.RUNTIME_FRAMEWORK] = builder.sha256_file(fixture["binary"])
            strip_calls: list[Path] = []
            codesign_calls: list[Path] = []
            stages: list[Path] = []

            def fake_command(args, **kwargs):
                rendered = [str(arg) for arg in args]
                if rendered[:2] == ["xcrun", "strip"]:
                    binary = Path(rendered[-1])
                    strip_calls.append(binary)
                    binary.write_bytes(binary.read_bytes() + b"\0")
                    return ""
                if rendered[:2] == ["codesign", "--verify"]:
                    codesign_calls.append(Path(rendered[-1]))
                    return ""
                raise AssertionError(rendered)

            def fake_pinned_checks(source_arg, stage_arg, environment_arg):
                self.assertEqual(source_arg, source)
                self.assertEqual(environment_arg, environment)
                stages.append(stage_arg)
                self.assertEqual(
                    set(path.name for path in stage_arg.iterdir()),
                    {
                        *(f"{name}.framework" for name in builder.PACKAGED_FRAMEWORKS),
                        "dSYMs",
                    },
                )
                return {"validation": {"passed": True}}

            def fake_publish(stage, destination, publisher, environment_arg):
                self.assertEqual(publisher, source / "dependencies/publish-prefix.py")
                self.assertEqual(environment_arg, environment)
                shutil.copytree(stage, destination)
                shutil.rmtree(stage)

            with mock.patch.object(builder, "command", side_effect=fake_command), \
                    mock.patch.object(builder, "pinned_checks", side_effect=fake_pinned_checks), \
                    mock.patch.object(builder, "publish_directory", side_effect=fake_publish):
                destination, framework_report, result = builder.stage_and_publish(
                    source,
                    work,
                    output,
                    fixture["framework"],
                    fixture["dsym"],
                    gpu_prefix,
                    {"vmlinux": str(kernel_vmlinux)},
                    environment,
                )

            self.assertEqual(destination, builder.absolute_path(output) / "ios-arm64")
            self.assertEqual(result, {"checks": {"validation": {"passed": True}}, "runtime": framework_report["runtime"]})
            self.assertEqual(
                set(framework_report["frameworks"]),
                set(builder.PACKAGED_FRAMEWORKS),
            )
            self.assertEqual(
                set(framework_report["framework_binaries"]),
                set(builder.PACKAGED_FRAMEWORKS),
            )
            self.assertEqual(len(strip_calls), len(builder.PACKAGED_FRAMEWORKS))
            self.assertEqual(len(codesign_calls), 2 * len(builder.PACKAGED_FRAMEWORKS))
            self.assertEqual(len(stages), 1)
            self.assertFalse(stages[0].exists())
            self.assertEqual(list(destination.parent.glob(".ios-arm64-stage.*")), [])
            for name in builder.PACKAGED_FRAMEWORKS:
                framework = destination / f"{name}.framework"
                binary = framework / name
                dsym = destination / "dSYMs" / f"{name}.framework.dSYM"
                self.assertTrue(binary.is_file())
                self.assertTrue(dsym.is_dir())
                self.assertEqual(
                    (framework / "PrivacyInfo.xcprivacy").read_bytes(),
                    PRIVACY,
                )
                entry = framework_report["frameworks"][name]
                self.assertEqual(entry["source_binary_sha256"], pre_strip_hashes[name])
                self.assertEqual(entry["binary_sha256"], builder.sha256_file(binary))
                self.assertNotEqual(entry["binary_sha256"], pre_strip_hashes[name])
                self.assertEqual(
                    framework_report["framework_binaries"][name]["binary_sha256"],
                    entry["binary_sha256"],
                )
                self.assertTrue(entry["validation"]["code_signature"])
                self.assertTrue(
                    framework_report["framework_binaries"][name]["code_signature"]
                )

    def test_stage_and_publish_accepts_unsigned_ios_device_frameworks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = make_source(root)
            fixture = create_runtime_fixture(root, source=source, signed=False)
            gpu_prefix = root / "gpu"
            for name in builder.GPU_FRAMEWORKS:
                create_gpu_fixture(gpu_prefix, source, name, signed=False)
            output = root / "output"
            work = root / "work"
            work.mkdir()
            strip_calls: list[Path] = []

            def fake_command(args, **kwargs):
                rendered = [str(arg) for arg in args]
                if rendered[:2] == ["xcrun", "strip"]:
                    binary = Path(rendered[-1])
                    strip_calls.append(binary)
                    binary.write_bytes(binary.read_bytes() + b"\0")
                    return ""
                raise AssertionError(rendered)

            def fake_publish(stage, destination, publisher, environment_arg):
                shutil.copytree(stage, destination)
                shutil.rmtree(stage)

            with mock.patch.object(builder, "command", side_effect=fake_command), \
                    mock.patch.object(
                        builder,
                        "pinned_checks",
                        return_value={"validation": {"passed": True}},
                    ), \
                    mock.patch.object(
                        builder, "publish_directory", side_effect=fake_publish
                    ):
                destination, framework_report, _ = builder.stage_and_publish(
                    source,
                    work,
                    output,
                    fixture["framework"],
                    fixture["dsym"],
                    gpu_prefix,
                    {"vmlinux": str(fixture["kernel"])},
                    {},
                )

            self.assertTrue(destination.is_dir())
            self.assertEqual(len(strip_calls), len(builder.PACKAGED_FRAMEWORKS))
            for name in builder.PACKAGED_FRAMEWORKS:
                entry = framework_report["frameworks"][name]
                self.assertFalse(entry["validation"]["code_signature"])
                self.assertFalse(
                    framework_report["framework_binaries"][name]["code_signature"]
                )

    def test_stage_and_publish_cleans_stage_and_never_exposes_failed_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = make_source(root)
            fixture = create_runtime_fixture(
                root,
                source=source,
                exports=builder.REQUIRED_RUNTIME_EXPORTS[:-1],
            )
            gpu_prefix = root / "gpu"
            for name in builder.GPU_FRAMEWORKS:
                create_gpu_fixture(gpu_prefix, source, name)
            kernel_vmlinux = root / "accepted-vmlinux"
            kernel_vmlinux.write_bytes(KERNEL_BYTES)
            output = root / "output"
            with self.assertRaisesRegex(builder.BuildError, "missing mandatory host exports"):
                builder.stage_and_publish(
                    source,
                    root / "work",
                    output,
                    fixture["framework"],
                    fixture["dsym"],
                    gpu_prefix,
                    {"vmlinux": str(kernel_vmlinux)},
                    {},
                )
            self.assertFalse((output / "ios-arm64").exists())
            self.assertEqual(list(output.glob(".ios-arm64-stage.*")), [])

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = make_source(root)
            fixture = create_runtime_fixture(root, source=source)
            gpu_prefix = root / "gpu"
            for name in builder.GPU_FRAMEWORKS:
                create_gpu_fixture(gpu_prefix, source, name)
            kernel_vmlinux = root / "accepted-vmlinux"
            kernel_vmlinux.write_bytes(KERNEL_BYTES)
            output = root / "output"

            def corrupting_strip(args, **kwargs):
                rendered = [str(arg) for arg in args]
                if rendered[:2] == ["xcrun", "strip"]:
                    Path(rendered[-1]).write_bytes(b"corrupted")
                    return ""
                if rendered[:2] == ["codesign", "--verify"]:
                    return ""
                raise AssertionError(rendered)

            with mock.patch.object(builder, "command", side_effect=corrupting_strip):
                with self.assertRaisesRegex(builder.BuildError, "truncated Mach-O"):
                    builder.stage_and_publish(
                        source,
                        root / "work",
                        output,
                        fixture["framework"],
                        fixture["dsym"],
                        gpu_prefix,
                        {"vmlinux": str(kernel_vmlinux)},
                        {},
                    )
            self.assertFalse((output / "ios-arm64").exists())
            self.assertEqual(list(output.glob(".ios-arm64-stage.*")), [])

    def test_publish_directory_uses_exclusive_publish_then_atomic_swap(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            stage = root / "stage"
            destination = root / "destination"
            stage.mkdir()
            publisher = root / "publish-prefix.py"
            publisher.write_text("# fixture\n", encoding="utf-8")

            with mock.patch.object(
                builder,
                "run_command",
                return_value=(0, ""),
            ) as run:
                builder.publish_directory(stage, destination, publisher, {"ENV": "value"})
            run.assert_called_once_with(
                [builder.PYTHON, "-B", publisher, stage, destination],
                env={"ENV": "value"},
                capture=True,
                accept=(0, 1),
            )

            with mock.patch.object(
                builder,
                "run_command",
                side_effect=[(1, ""), (0, "")],
            ) as run:
                builder.publish_directory(stage, destination, publisher, {"ENV": "value"})
            self.assertEqual(
                run.call_args_list,
                [
                    mock.call(
                        [builder.PYTHON, "-B", publisher, stage, destination],
                        env={"ENV": "value"},
                        capture=True,
                        accept=(0, 1),
                    ),
                    mock.call(
                        [builder.PYTHON, "-B", publisher, "--swap", stage, destination],
                        env={"ENV": "value"},
                        capture=True,
                    ),
                ],
            )
            self.assertFalse(stage.exists())


class MachOHelperTests(unittest.TestCase):
    def test_inspect_macho_reads_headers_sections_symbols_and_signature(self) -> None:
        self.assertEqual(builder.LC_RPATH, 0x8000001C)
        binary = build_macho(
            filetype=builder.MH_DYLIB,
            sections=[("__TEXT", "__uml_elf", b"kernel"), ("__TEXT", "__cstring", b"text\0")],
            exports=["_kernarium_runtime_get_api_v28", "_sample"],
            symbols=["_local"],
            dependencies=["@rpath/MesaEGL.framework/MesaEGL", "/usr/lib/libSystem.B.dylib"],
            rpaths=["@loader_path/.."],
            id_name="@rpath/KRuntime_6_18_4K.framework/KRuntime_6_18_4K",
            signed=True,
            build_version=(2, 26 << 16, 27 << 16),
        )
        report = builder.inspect_macho(binary)
        self.assertEqual(report["architecture"], "arm64")
        self.assertEqual(report["filetype"], builder.MH_DYLIB)
        self.assertEqual(report["platform"] if "platform" in report else report["build_version"], (2, 26 << 16, 27 << 16))
        self.assertEqual(report["uuid"], DEFAULT_UUID.hex())
        self.assertEqual(report["rpaths"], ["@loader_path/.."])
        self.assertEqual(report["id_name"], "@rpath/KRuntime_6_18_4K.framework/KRuntime_6_18_4K")
        self.assertEqual(report["exports"], {"_kernarium_runtime_get_api_v28", "_sample"})
        self.assertEqual(builder.section_bytes(binary, report, ("__TEXT", "__uml_elf")), b"kernel")
        self.assertIsNotNone(report["code_signature"])

    def test_inspect_macho_rejects_non_thin_bad_signature_and_bounds(self) -> None:
        binary = build_macho(
            filetype=builder.MH_DYLIB,
            sections=[("__TEXT", "__cstring", b"text\0")],
            exports=["_sample"],
            signed=True,
            build_version=(2, 26 << 16, 27 << 16),
        )
        with self.assertRaisesRegex(ValueError, "thin little-endian"):
            builder.inspect_macho(b"\xca\xfe\xba\xbe" + binary[4:])
        corrupted = bytearray(binary)
        marker = struct.pack(">I", 0xFADE0CC0)
        position = corrupted.rfind(marker)
        self.assertGreaterEqual(position, 0)
        corrupted[position : position + 4] = b"\0\0\0\0"
        with self.assertRaisesRegex(ValueError, "superblob magic"):
            builder.inspect_macho(bytes(corrupted))

    def test_dsym_requires_matching_uuid_debug_info_and_kernel_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            kernel = root / "vmlinux"
            kernel.write_bytes(KERNEL_BYTES)
            dsym = root / "KRuntime_6_18_4K.framework.dSYM"
            dwarf = build_macho(
                filetype=builder.MH_DSYM,
                sections=[
                    ("__DWARF", "__debug_info", b"debug" * 10),
                    ("__TEXT", "__uml_elf", KERNEL_BYTES),
                ],
                symbols=("___uml_kernel_symbols",),
            )
            write_dsym(dsym, builder.RUNTIME_FRAMEWORK, dwarf)
            report = builder.validate_dsym(
                dsym,
                DEFAULT_UUID.hex(),
                label=builder.RUNTIME_FRAMEWORK,
                kernel_vmlinux=kernel,
                require_kernel_marker=True,
            )
            self.assertEqual(report["uuid"], DEFAULT_UUID.hex())
            with self.assertRaisesRegex(ValueError, "does not match binary UUID"):
                builder.validate_dsym(
                    dsym,
                    SECOND_UUID.hex(),
                    label=builder.RUNTIME_FRAMEWORK,
                    kernel_vmlinux=kernel,
                    require_kernel_marker=True,
                )
            no_marker = build_macho(
                filetype=builder.MH_DSYM,
                sections=[
                    ("__DWARF", "__debug_info", b"debug" * 10),
                    ("__TEXT", "__uml_elf", KERNEL_BYTES),
                ],
            )
            write_dsym(dsym, builder.RUNTIME_FRAMEWORK, no_marker)
            with self.assertRaisesRegex(ValueError, "kernel symbol marker"):
                builder.validate_dsym(
                    dsym,
                    DEFAULT_UUID.hex(),
                    label=builder.RUNTIME_FRAMEWORK,
                    kernel_vmlinux=kernel,
                    require_kernel_marker=True,
                )
            no_debug = build_macho(
                filetype=builder.MH_DSYM,
                sections=[("__TEXT", "__uml_elf", KERNEL_BYTES)],
                symbols=("___uml_kernel_symbols",),
            )
            write_dsym(dsym, builder.RUNTIME_FRAMEWORK, no_debug)
            with self.assertRaisesRegex(ValueError, "no DWARF debug information"):
                builder.validate_dsym(
                    dsym,
                    DEFAULT_UUID.hex(),
                    label=builder.RUNTIME_FRAMEWORK,
                    kernel_vmlinux=kernel,
                    require_kernel_marker=True,
                )
            wrong_size = build_macho(
                filetype=builder.MH_DSYM,
                sections=[
                    ("__DWARF", "__debug_info", b"debug" * 10),
                    ("__TEXT", "__uml_elf", b"\0" * (len(KERNEL_BYTES) - 1)),
                ],
                symbols=("___uml_kernel_symbols",),
            )
            write_dsym(dsym, builder.RUNTIME_FRAMEWORK, wrong_size)
            with self.assertRaisesRegex(ValueError, "kernel carrier is"):
                builder.validate_dsym(
                    dsym,
                    DEFAULT_UUID.hex(),
                    label=builder.RUNTIME_FRAMEWORK,
                    kernel_vmlinux=kernel,
                    require_kernel_marker=True,
                )


class FrameworkValidationTests(unittest.TestCase):
    def test_runtime_validation_accepts_exact_image_boot_only_framework(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            fixture = create_runtime_fixture(Path(temporary))
            report = builder.validate_runtime_framework(
                fixture["framework"],
                fixture["dsym"],
                fixture["kernel"],
                fixture["source"],
            )
        self.assertEqual(report["path"], str(fixture["framework"]))
        self.assertEqual(report["architecture"], "arm64")
        self.assertEqual(report["platform"], 2)
        self.assertEqual(report["minimum_ios"], "26.0.0")
        self.assertEqual(report["sdk"], "27.0.0")
        self.assertEqual(report["uuid"], DEFAULT_UUID.hex())
        self.assertTrue(report["code_signature"])
        self.assertEqual(report["exports"], list(builder.REQUIRED_RUNTIME_EXPORTS))
        self.assertEqual(report["dependencies"], sorted(builder.REQUIRED_RUNTIME_DEPENDENCIES))
        self.assertTrue(report["image_boot_only"])
        self.assertTrue(report["boot_base_sections_absent"])
        self.assertEqual(report["kernel_carrier"]["sha256"], builder.sha256_bytes(KERNEL_BYTES))
        self.assertEqual(report["dSYM"]["uuid"], DEFAULT_UUID.hex())
        self.assertEqual(
            report["dSYM"]["kernel_symbols"]["sha256"],
            builder.sha256_bytes(KERNEL_BYTES),
        )

    def test_runtime_validation_accepts_unsigned_ios_device_framework(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            fixture = create_runtime_fixture(Path(temporary), signed=False)
            report = builder.validate_runtime_framework(
                fixture["framework"],
                fixture["dsym"],
                fixture["kernel"],
                fixture["source"],
            )
        self.assertFalse(report["code_signature"])

    def test_runtime_validation_accepts_arm64_gadget_engine(self) -> None:
        arm64_gadget_engine = (
            "__ZN3uml3cpu5arm646detail18make_gadget_engine"
            "ENS0_19EngineConfigurationE"
        )
        with tempfile.TemporaryDirectory() as temporary:
            fixture = create_runtime_fixture(
                Path(temporary),
                exports=(*builder.REQUIRED_RUNTIME_EXPORTS, arm64_gadget_engine),
            )
            report = builder.validate_runtime_framework(
                fixture["framework"],
                fixture["dsym"],
                fixture["kernel"],
                fixture["source"],
            )
        self.assertEqual(report["path"], str(fixture["framework"]))

    def test_runtime_host_markers_do_not_scan_embedded_kernel_carrier(self) -> None:
        kernel_bytes = KERNEL_BYTES + b"FEXMemJIT"
        with tempfile.TemporaryDirectory() as temporary:
            fixture = create_runtime_fixture(
                Path(temporary),
                kernel_bytes=kernel_bytes,
            )
            report = builder.validate_runtime_framework(
                fixture["framework"],
                fixture["dsym"],
                fixture["kernel"],
                fixture["source"],
            )
        self.assertEqual(
            report["kernel_carrier"]["sha256"],
            builder.sha256_bytes(kernel_bytes),
        )

    def test_runtime_validation_rejects_each_unsafe_or_wrong_binary_shape(self) -> None:
        cases = (
            (
                "missing-export",
                {"exports": builder.REQUIRED_RUNTIME_EXPORTS[:-1]},
                "missing mandatory host exports",
            ),
            (
                "forbidden-export",
                {"exports": (*builder.REQUIRED_RUNTIME_EXPORTS, "_FEXMemJIT")},
                "exports disallowed runtime code",
            ),
            (
                "forbidden-x86-gadget-export",
                {
                    "exports": (
                        *builder.REQUIRED_RUNTIME_EXPORTS,
                        "__ZN3uml3cpu6x86_6418make_gadget_engineEv",
                    )
                },
                "exports disallowed runtime code",
            ),
            (
                "forbidden-host-marker",
                {"extra_markers": b"FEXMemJIT"},
                "carries disallowed host markers",
            ),
            (
                "boot-base-section",
                {"boot_base": True},
                "retains boot-base carrier sections",
            ),
            (
                "wrong-rpath",
                {"rpaths": ("@loader_path/..", "@executable_path/Frameworks")},
                "invalid runtime rpaths",
            ),
            (
                "missing-dependency",
                {"dependencies": builder.REQUIRED_RUNTIME_DEPENDENCIES[:-1]},
                "missing required dependencies",
            ),
            (
                "extra-rpath-dependency",
                {
                    "dependencies": (
                        *builder.REQUIRED_RUNTIME_DEPENDENCIES,
                        "@rpath/Lavapipe.framework/Lavapipe",
                    )
                },
                "depends on undeclared @rpath frameworks",
            ),
            (
                "forbidden-dependency",
                {
                    "dependencies": (
                        *builder.REQUIRED_RUNTIME_DEPENDENCIES,
                        "/usr/local/lib/libFEXCore.dylib",
                    )
                },
                "depends on disallowed library",
            ),
            (
                "wrong-install-name",
                {"id_name": "@rpath/Wrong.framework/Wrong"},
                "install name is",
            ),
            (
                "wrong-platform",
                {"platform": 1},
                "not built for the iOS device platform",
            ),
            (
                "wrong-minimum-os",
                {"minimum": 25 << 16},
                "must target iOS 26",
            ),
            (
                "wrong-sdk",
                {"sdk": 26 << 16},
                "must be built with the iOS 27 SDK",
            ),
            (
                "wrong-api-stamp",
                {"stamp": API_VERSION - 1},
                "runtime API stamp is",
            ),
            (
                "dsym-only-marker-in-binary",
                {"symbols": ("___uml_kernel_symbols",)},
                "carries the dSYM-only embedded-kernel symbol marker",
            ),
        )
        for name, options, message in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                fixture = create_runtime_fixture(Path(temporary), **options)
                with self.assertRaisesRegex(builder.BuildError, message):
                    builder.validate_runtime_framework(
                        fixture["framework"],
                        fixture["dsym"],
                        fixture["kernel"],
                        fixture["source"],
                    )

    def test_runtime_validation_rejects_carrier_and_privacy_mismatches(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            fixture = create_runtime_fixture(Path(temporary))
            fixture["kernel"].write_bytes(KERNEL_BYTES + b"different")
            with self.assertRaisesRegex(builder.BuildError, "kernel carrier does not match"):
                builder.validate_runtime_framework(
                    fixture["framework"],
                    fixture["dsym"],
                    fixture["kernel"],
                    fixture["source"],
                )
        with tempfile.TemporaryDirectory() as temporary:
            fixture = create_runtime_fixture(Path(temporary))
            (fixture["framework"] / "PrivacyInfo.xcprivacy").write_bytes(
                PRIVACY.replace(b"<false/>", b"<true/>")
            )
            with self.assertRaisesRegex(builder.BuildError, "PrivacyInfo.xcprivacy differs"):
                builder.validate_runtime_framework(
                    fixture["framework"],
                    fixture["dsym"],
                    fixture["kernel"],
                    fixture["source"],
                )

    def test_gpu_validation_accepts_all_three_frameworks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = make_source(root)
            for name in builder.GPU_FRAMEWORKS:
                with self.subTest(name=name):
                    fixture = create_gpu_fixture(root, source, name)
                    report = builder.validate_gpu_framework(
                        fixture["framework"],
                        fixture["dsym"],
                        source,
                        name,
                    )
                    self.assertEqual(report["architecture"], "arm64")
                    self.assertEqual(report["platform"], 2)
                    self.assertEqual(report["minimum_ios"], "26.0.0")
                    self.assertEqual(report["sdk"], "27.0.0")
                    self.assertEqual(report["install_name"], f"@rpath/{name}.framework/{name}")
                    self.assertEqual(report["info"]["bundle_identifier"], builder.GPU_BUNDLE_IDENTIFIERS[name])
                    self.assertEqual(report["dSYM"]["uuid"], DEFAULT_UUID.hex())
                    self.assertTrue(report["code_signature"])

    def test_gpu_validation_accepts_unsigned_ios_device_frameworks(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = make_source(root)
            for name in builder.GPU_FRAMEWORKS:
                with self.subTest(name=name):
                    fixture = create_gpu_fixture(root, source, name, signed=False)
                    report = builder.validate_gpu_framework(
                        fixture["framework"],
                        fixture["dsym"],
                        source,
                        name,
                    )
                    self.assertFalse(report["code_signature"])

    def test_gpu_validation_rejects_unsafe_identity_and_dsym_errors(self) -> None:
        cases = (
            ("wrong-install-name", {"id_name": "@rpath/Wrong.framework/Wrong"}, "install name is"),
            ("wrong-bundle-id", {"identifier": "com.example.wrong"}, "CFBundleIdentifier is"),
            (
                "forbidden-marker",
                {"extra_markers": b"FEXMemJIT"},
                "carries disallowed host markers",
            ),
            (
                "kernel-section",
                {
                    "extra_sections": (
                        (builder.KERNEL_SECTION[0], builder.KERNEL_SECTION[1], b"kernel"),
                    )
                },
                "unexpectedly carries the embedded-kernel section",
            ),
            ("wrong-uuid-dsym", {"dsym_uuid": SECOND_UUID}, "does not match binary UUID"),
            ("kernel-marker-in-gpu-dsym", {"dsym_marker": True}, "unexpectedly carries the embedded-kernel symbol marker"),
            ("no-debug-info", {"dsym_debug_info": False}, "no DWARF debug information"),
        )
        for name, options, message in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                source = make_source(root)
                fixture = create_gpu_fixture(
                    root,
                    source,
                    "MesaGallium",
                    **options,
                )
                with self.assertRaisesRegex(builder.BuildError, message):
                    builder.validate_gpu_framework(
                        fixture["framework"],
                        fixture["dsym"],
                        source,
                        "MesaGallium",
                    )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = make_source(root)
            fixture = create_gpu_fixture(root, source, "MesaEGL")
            (fixture["framework"] / "PrivacyInfo.xcprivacy").write_bytes(
                PRIVACY.replace(b"<false/>", b"<true/>")
            )
            with self.assertRaisesRegex(builder.BuildError, "PrivacyInfo.xcprivacy differs"):
                builder.validate_gpu_framework(
                    fixture["framework"],
                    fixture["dsym"],
                    source,
                    "MesaEGL",
                )

    def test_strict_codesign_accepts_binary_or_bundle_and_reports_both_failures(self) -> None:
        binary = Path("/fixture/Test.framework/Test")
        framework = Path("/fixture/Test.framework")
        observed: list[list[str | Path]] = []

        def succeed(args, **kwargs):
            observed.append(list(args))
            return ""

        with mock.patch.object(builder, "command", side_effect=succeed):
            builder.verify_codesign(binary, framework, "Test")
        self.assertEqual(
            observed,
            [["codesign", "--verify", "--strict", binary]],
        )

        observed.clear()

        def binary_fails(args, **kwargs):
            observed.append(list(args))
            if list(args)[-1] == binary:
                raise builder.BuildError("binary failed")
            return ""

        with mock.patch.object(builder, "command", side_effect=binary_fails):
            builder.verify_codesign(binary, framework, "Test")
        self.assertEqual(
            observed,
            [
                ["codesign", "--verify", "--strict", binary],
                ["codesign", "--verify", "--strict", framework],
            ],
        )

        with mock.patch.object(
            builder,
            "command",
            side_effect=lambda args, **kwargs: (_ for _ in ()).throw(
                builder.BuildError("signature mismatch")
            ),
        ):
            with self.assertRaisesRegex(
                builder.BuildError,
                "code signature failed strict verification",
            ):
                builder.verify_codesign(binary, framework, "Test")


class FullBuildTests(unittest.TestCase):
    def test_build_with_verified_reuse_inputs_wires_cmake_stage_and_skip_policy_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            work = root / "work"
            output = root / "output"
            receipt = root / "receipt.json"
            gpu_prefix = root / "gpu-prefix"
            network_prefix = root / "network-prefix"
            kernel_artifact = root / "accepted-kernel"
            for directory in (gpu_prefix, network_prefix, kernel_artifact):
                directory.mkdir()
            kernel_report = {
                "release_id": builder.KERNEL_RELEASE_ID,
                "directory": str(kernel_artifact),
                "vmlinux": str(kernel_artifact / "kernel/vmlinux"),
            }
            frameworks = {
                name: {"framework_name": f"{name}.framework", "binary_sha256": f"{index}" * 64}
                for index, name in enumerate(builder.PACKAGED_FRAMEWORKS, start=1)
            }
            framework_binaries = {
                name: {
                    "framework": f"{name}.framework",
                    "binary_sha256": frameworks[name]["binary_sha256"],
                    "size_bytes": 123,
                }
                for name in builder.PACKAGED_FRAMEWORKS
            }
            runtime_validation = {"path": "runtime", "image_boot_only": True}
            checks = {"fixture": {"passed": True, "result": "ok"}}
            stage_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
            command_calls: list[tuple[list[str | Path], dict[str, object]]] = []

            @contextmanager
            def fake_patched(source_arg, work_arg):
                self.assertEqual(source_arg, source.resolve())
                self.assertEqual(work_arg, work.resolve())
                destination = work_arg / "sources/kernarium-image-boot-only"
                yield destination, builder.PATCH_SHA256

            def fake_command(args, **kwargs):
                command_calls.append((list(args), dict(kwargs)))
                return ""

            def fake_stage(*args, **kwargs):
                stage_calls.append((args, kwargs))
                return (
                    output.resolve() / "ios-arm64",
                    {
                        "frameworks": frameworks,
                        "framework_binaries": framework_binaries,
                        "runtime": runtime_validation,
                        "checks": checks,
                    },
                    {"checks": checks, "runtime": runtime_validation},
                )

            with mock.patch.object(builder, "verify_patch", return_value=builder.PATCH_SHA256), \
                    mock.patch.object(
                        builder,
                        "validate_host",
                        return_value={
                            "system": "macOS",
                            "architecture": "arm64",
                            "xcode": "Xcode 27.1",
                            "iphoneos_sdk": "27.2",
                            "macosx_sdk": "27.2",
                        },
                    ), \
                    mock.patch.object(builder, "verify_source", return_value=builder.SOURCE_COMMIT), \
                    mock.patch.object(
                        builder,
                        "load_kernel_descriptor",
                        return_value=dict(builder.EXPECTED_KERNEL_DESCRIPTOR),
                    ), \
                    mock.patch.object(
                        builder,
                        "check_disk_space",
                        return_value={"checked_path": str(root), "available_bytes": 1, "required_bytes": 1},
                    ), \
                    mock.patch.object(builder, "verify_kernel_artifact", return_value=kernel_report) as verify_kernel, \
                    mock.patch.object(builder, "patched_source", side_effect=fake_patched), \
                    mock.patch.object(builder, "command", side_effect=fake_command), \
                    mock.patch.object(builder, "stage_and_publish", side_effect=fake_stage):
                report = builder.build(
                    source,
                    work,
                    output,
                    receipt,
                    kernel_artifact=kernel_artifact,
                    apple_gpu_prefix=gpu_prefix,
                    ios_network_prefix=network_prefix,
                    host_tools_prefix=root / "unused-host-tools",
                    jobs=5,
                    min_free_gb=32,
                    stop_after="framework",
                )

            self.assertTrue(report["complete"])
            self.assertEqual(json.loads(receipt.read_text(encoding="utf-8")), report)
            self.assertEqual(report["source"]["commit"], builder.SOURCE_COMMIT)
            self.assertEqual(report["frameworks"], frameworks)
            self.assertEqual(report["framework_binaries"], framework_binaries)
            self.assertEqual(report["runtime"], runtime_validation)
            self.assertEqual(report["checks"], checks)
            self.assertEqual(report["output"]["slice"], str(output.resolve() / "ios-arm64"))
            self.assertEqual(
                {
                    key: report[key]
                    for key in (
                        "guest_signature_verification",
                        "apple_boot_authorization_required",
                        "signature_policy",
                        "guest_execution_proven",
                        "android_guest_built",
                        "android_runtime_packaged",
                        "ios_userspace_boot_proven",
                    )
                },
                {
                    "guest_signature_verification": False,
                    "apple_boot_authorization_required": False,
                    "signature_policy": "skipped-idroid-parity",
                    "guest_execution_proven": False,
                    "android_guest_built": False,
                    "android_runtime_packaged": False,
                    "ios_userspace_boot_proven": False,
                },
            )
            self.assertEqual(
                report["dependencies"],
                {
                    "host_tools": {
                        "prefix": None,
                        "required": False,
                        "reason": "using prebuilt accepted kernel artifact",
                    },
                    "apple_gpu": {
                        "prefix": str(builder.absolute_path(gpu_prefix)),
                        "reused_existing": True,
                    },
                    "ios_network": {
                        "prefix": str(builder.absolute_path(network_prefix)),
                        "reused_existing": True,
                    },
                },
            )
            verify_kernel.assert_called_once()
            verify_kernel_call = verify_kernel.call_args.args
            self.assertEqual(verify_kernel_call[:2], (source.resolve(), kernel_artifact))

            self.assertEqual(len(stage_calls), 1)
            stage_args = stage_calls[0][0]
            self.assertEqual(stage_args[0], source.resolve())
            self.assertEqual(stage_args[1], work.resolve())
            self.assertEqual(stage_args[2], builder.absolute_path(output))
            self.assertEqual(
                stage_args[3],
                work.resolve()
                / "sources/kernarium-image-boot-only/.build/kernarium-runtime-ios-device/Kernarium/Runtime/KRuntime_6_18_4K.framework",
            )
            self.assertEqual(
                stage_args[4],
                work.resolve()
                / "sources/kernarium-image-boot-only/.build/kernarium-runtime-ios-device/Kernarium/Runtime/KRuntime_6_18_4K.framework.dSYM",
            )
            self.assertEqual(stage_args[5], builder.absolute_path(gpu_prefix))
            self.assertEqual(stage_args[6], kernel_report)

            self.assertEqual(len(command_calls), 4)
            self.assertEqual(
                command_calls[0][0],
                [
                    source.resolve() / "dependencies/build-apple-gpu.sh",
                    "--platform",
                    "ios",
                    "--prefix",
                    builder.absolute_path(gpu_prefix),
                    "--verify-only",
                ],
            )
            self.assertEqual(
                command_calls[1][0],
                [
                    source.resolve() / "dependencies/build-ios-network.sh",
                    "--platform",
                    "ios",
                    "--prefix",
                    builder.absolute_path(network_prefix),
                    "--verify-only",
                ],
            )
            self.assertEqual(
                command_calls[2][0],
                [
                    "cmake",
                    "--preset",
                    "kernarium-ios-device",
                    "-DUML_KERNARIUM_IMAGE_BOOT_ONLY=ON",
                    f"-DUML_MAINLINE_618_KERNEL_ARTIFACT_DIR={kernel_report['directory']}",
                    f"-DUML_APPLE_GPU_DEPENDENCY_PREFIX={builder.absolute_path(gpu_prefix)}",
                    f"-DUML_IOS_NETWORK_DEPENDENCY_PREFIX={builder.absolute_path(network_prefix)}",
                ],
            )
            self.assertEqual(
                command_calls[3][0],
                [
                    "cmake",
                    "--build",
                    "--preset",
                    "kernarium-ios-device",
                    "--parallel",
                    "5",
                ],
            )
            for _, kwargs in command_calls[2:]:
                self.assertEqual(kwargs["cwd"], work.resolve() / "sources/kernarium-image-boot-only")

    def test_build_partial_stages_stop_without_launching_later_work(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            work = root / "work"
            output = root / "output"
            receipt = root / "host-tools-receipt.json"
            host_tools = root / "host-tools"
            host_tools.mkdir()
            command_calls: list[list[str | Path]] = []
            common = {
                "validate_host": mock.patch.object(
                    builder,
                    "validate_host",
                    return_value={
                        "system": "macOS",
                        "architecture": "arm64",
                        "xcode": "Xcode 27.1",
                        "iphoneos_sdk": "27.2",
                        "macosx_sdk": "27.2",
                    },
                ),
                "verify_source": mock.patch.object(
                    builder,
                    "verify_source",
                    return_value=builder.SOURCE_COMMIT,
                ),
                "load_kernel_descriptor": mock.patch.object(
                    builder,
                    "load_kernel_descriptor",
                    return_value=dict(builder.EXPECTED_KERNEL_DESCRIPTOR),
                ),
                "check_disk_space": mock.patch.object(
                    builder,
                    "check_disk_space",
                    return_value={
                        "checked_path": str(root),
                        "available_bytes": 1,
                        "required_bytes": 1,
                    },
                ),
            }
            with mock.patch.object(builder, "verify_patch", return_value=builder.PATCH_SHA256), \
                    common["validate_host"], \
                    common["verify_source"], \
                    common["load_kernel_descriptor"], \
                    common["check_disk_space"], \
                    mock.patch.object(
                        builder,
                        "command",
                        side_effect=lambda args, **kwargs: command_calls.append(list(args)) or "",
                    ), \
                    mock.patch.object(builder, "ensure_apple_gpu") as ensure_gpu, \
                    mock.patch.object(builder, "ensure_ios_network") as ensure_network:
                partial = builder.build(
                    source,
                    work,
                    output,
                    receipt,
                    host_tools_prefix=host_tools,
                    stop_after="host-tools",
                )
            self.assertFalse(partial["complete"])
            self.assertEqual(partial["stopped_after"], "host-tools")
            self.assertEqual(partial["next_stage"], "gpu")
            self.assertEqual(
                partial["dependencies"],
                {
                    "host_tools": {
                        "prefix": str(builder.absolute_path(host_tools)),
                        "reused_existing": True,
                    }
                },
            )
            self.assertEqual(json.loads(receipt.read_text(encoding="utf-8")), partial)
            self.assertEqual(
                command_calls,
                [
                    [
                        source.resolve() / "dependencies/build-kernel-host-tools.sh",
                        "--verify-only",
                        "--output",
                        builder.absolute_path(host_tools),
                    ]
                ],
            )
            ensure_gpu.assert_not_called()
            ensure_network.assert_not_called()

            kernel_receipt = root / "kernel-receipt.json"
            gpu_prefix = root / "gpu"
            network_prefix = root / "network"
            kernel_artifact = root / "kernel"
            for directory in (gpu_prefix, network_prefix, kernel_artifact):
                directory.mkdir()
            kernel_report = {
                "release_id": builder.KERNEL_RELEASE_ID,
                "directory": str(kernel_artifact),
            }
            verify_calls: list[tuple[str, list[str | Path]]] = []

            def verify_only_command(args, **kwargs):
                title = Path(args[0]).name
                verify_calls.append((title, list(args)))
                return ""

            with mock.patch.object(builder, "build_kernel_artifact") as build_kernel, \
                    mock.patch.object(builder, "verify_kernel_artifact", return_value=kernel_report), \
                    mock.patch.object(builder, "command", side_effect=verify_only_command), \
                    mock.patch.object(builder, "patched_source") as patched, \
                    common["validate_host"], \
                    common["verify_source"], \
                    common["load_kernel_descriptor"], \
                    common["check_disk_space"]:
                partial_kernel = builder.build(
                    source,
                    work,
                    output,
                    kernel_receipt,
                    kernel_artifact=kernel_artifact,
                    apple_gpu_prefix=gpu_prefix,
                    ios_network_prefix=network_prefix,
                    stop_after="kernel",
                )
            self.assertFalse(partial_kernel["complete"])
            self.assertEqual(partial_kernel["stopped_after"], "kernel")
            self.assertEqual(partial_kernel["next_stage"], "framework")
            self.assertEqual(partial_kernel["kernel"], kernel_report)
            self.assertEqual(partial_kernel["dependencies"]["host_tools"]["required"], False)
            self.assertEqual(
                verify_calls,
                [
                    (
                        "build-apple-gpu.sh",
                        [
                            source.resolve() / "dependencies/build-apple-gpu.sh",
                            "--platform",
                            "ios",
                            "--prefix",
                            builder.absolute_path(gpu_prefix),
                            "--verify-only",
                        ],
                    ),
                    (
                        "build-ios-network.sh",
                        [
                            source.resolve() / "dependencies/build-ios-network.sh",
                            "--platform",
                            "ios",
                            "--prefix",
                            builder.absolute_path(network_prefix),
                            "--verify-only",
                        ],
                    ),
                ],
            )
            build_kernel.assert_not_called()
            patched.assert_not_called()
            self.assertEqual(json.loads(kernel_receipt.read_text(encoding="utf-8")), partial_kernel)

    def test_build_from_clean_work_builds_dependencies_kernel_and_framework_in_order(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            work = root / "work"
            output = root / "output"
            receipt = root / "receipt.json"
            objcopy = root / "llvm-objcopy"
            objcopy.write_bytes(b"objcopy")
            order: list[str] = []
            build_args: list[tuple[tuple[object, ...], dict[str, object]]] = []
            command_calls: list[tuple[list[str | Path], dict[str, object]]] = []
            kernel_report = {
                "release_id": builder.KERNEL_RELEASE_ID,
                "directory": str(work.resolve() / "kernel/artifacts" / builder.KERNEL_DIRECTORY_NAME),
                "vmlinux": str(work.resolve() / "kernel/artifacts" / builder.KERNEL_DIRECTORY_NAME / "kernel/vmlinux"),
            }
            framework_binaries = {
                name: {"binary_sha256": "a" * 64, "size_bytes": 1, "framework": f"{name}.framework"}
                for name in builder.PACKAGED_FRAMEWORKS
            }
            runtime = {"image_boot_only": True}
            checks = {"fixture": {"passed": True}}

            @contextmanager
            def fake_patched(source_arg, work_arg):
                order.append("patched")
                yield work_arg / "sources/kernarium-image-boot-only", builder.PATCH_SHA256

            def fake_stage(*args, **kwargs):
                order.append("stage")
                return (
                    builder.absolute_path(output) / "ios-arm64",
                    {
                        "frameworks": {},
                        "framework_binaries": framework_binaries,
                        "runtime": runtime,
                        "checks": checks,
                    },
                    {"checks": checks, "runtime": runtime},
                )

            with mock.patch.object(builder, "verify_patch", return_value=builder.PATCH_SHA256), \
                    mock.patch.object(
                        builder,
                        "validate_host",
                        return_value={
                            "system": "macOS",
                            "architecture": "arm64",
                            "xcode": "Xcode 27.1",
                            "iphoneos_sdk": "27.2",
                            "macosx_sdk": "27.2",
                        },
                    ), \
                    mock.patch.object(builder, "verify_source", return_value=builder.SOURCE_COMMIT), \
                    mock.patch.object(
                        builder,
                        "load_kernel_descriptor",
                        return_value=dict(builder.EXPECTED_KERNEL_DESCRIPTOR),
                    ), \
                    mock.patch.object(
                        builder,
                        "check_disk_space",
                        return_value={"checked_path": str(root), "available_bytes": 1, "required_bytes": 1},
                    ), \
                    mock.patch.object(
                        builder,
                        "ensure_host_tools",
                        side_effect=lambda *args, **kwargs: order.append("host-tools") or {"prefix": "host", "reused_existing": False},
                    ) as ensure_host, \
                    mock.patch.object(
                        builder,
                        "ensure_apple_gpu",
                        side_effect=lambda *args, **kwargs: order.append("gpu") or {"prefix": "gpu", "reused_existing": False},
                    ) as ensure_gpu, \
                    mock.patch.object(
                        builder,
                        "ensure_ios_network",
                        side_effect=lambda *args, **kwargs: order.append("network") or {"prefix": "network", "reused_existing": False},
                    ) as ensure_network, \
                    mock.patch.object(builder, "resolve_llvm_objcopy", return_value=objcopy) as resolve_objcopy, \
                    mock.patch.object(
                        builder,
                        "build_kernel_artifact",
                        side_effect=lambda *args, **kwargs: build_args.append((args, kwargs)) or order.append("kernel") or kernel_report,
                    ), \
                    mock.patch.object(builder, "patched_source", side_effect=fake_patched), \
                    mock.patch.object(
                        builder,
                        "command",
                        side_effect=lambda args, **kwargs: command_calls.append((list(args), dict(kwargs))) or "",
                    ), \
                    mock.patch.object(builder, "stage_and_publish", side_effect=fake_stage):
                report = builder.build(
                    source,
                    work,
                    output,
                    receipt,
                    jobs=6,
                    min_free_gb=32,
                    stop_after="framework",
                )

            self.assertTrue(report["complete"])
            self.assertEqual(
                order,
                ["host-tools", "patched", "gpu", "network", "kernel", "patched", "stage"],
            )
            resolve_objcopy.assert_called_once()
            enough = report["dependencies"]
            self.assertFalse(enough["host_tools"]["reused_existing"])
            self.assertFalse(enough["apple_gpu"]["reused_existing"])
            self.assertFalse(enough["ios_network"]["reused_existing"])
            ensure_host.assert_called_once()
            ensure_gpu.assert_called_once()
            ensure_network.assert_called_once()
            self.assertEqual(
                ensure_gpu.call_args.args[0],
                work.resolve() / "sources/kernarium-image-boot-only",
            )
            self.assertEqual(
                ensure_host.call_args.args[0],
                source.resolve(),
            )
            self.assertEqual(ensure_host.call_args.args[1], work.resolve())
            self.assertEqual(ensure_host.call_args.args[2], 6)
            self.assertEqual(
                ensure_host.call_args.args[3]["UML_KERNEL_OBJCOPY"],
                str(objcopy),
            )
            self.assertEqual(len(build_args), 1)
            args, kwargs = build_args[0]
            self.assertEqual(
                args,
                (source.resolve(), work.resolve(), 6, objcopy, ensure_host.call_args.args[3]),
            )
            self.assertEqual(kwargs, {})
            self.assertEqual(len(command_calls), 2)
            self.assertEqual(command_calls[0][0][0], "cmake")
            self.assertIn("-DUML_KERNARIUM_IMAGE_BOOT_ONLY=ON", command_calls[0][0])
            self.assertEqual(report["kernel"], kernel_report)
            self.assertEqual(json.loads(receipt.read_text(encoding="utf-8")), report)


if __name__ == "__main__":
    unittest.main()
