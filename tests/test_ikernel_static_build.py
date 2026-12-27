#!/usr/bin/env python3
"""Focused contracts for the pinned static ikernel ELF builder."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/firmware/ikernel_static_build.py"
SPEC = importlib.util.spec_from_file_location("ikernel_static_build", SCRIPT)
ikernel = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(ikernel)


def elf64_aarch64(program_headers: list[tuple[int, int, bytes]] | None = None,
                  *, elf_class: int = 2, machine: int = 183) -> bytes:
    """Create a minimal ELF with entries `(type, offset, payload)` for parser tests."""
    program_headers = program_headers or [(1, 0, b"")]
    header_size = 64
    entry_size = 56
    program_offset = header_size
    payload_start = program_offset + entry_size * len(program_headers)
    output = bytearray(payload_start)
    output[:4] = b"\x7fELF"
    output[4] = elf_class
    output[5] = 1
    output[6] = 1
    struct.pack_into("<HHI", output, 16, 2, machine, 1)
    struct.pack_into("<Q", output, 32, program_offset)
    struct.pack_into("<HHH", output, 52, header_size, entry_size, len(program_headers))
    for index, (kind, requested_offset, payload) in enumerate(program_headers):
        offset = requested_offset if requested_offset else payload_start
        position = program_offset + index * entry_size
        struct.pack_into("<I", output, position, kind)
        struct.pack_into("<Q", output, position + 8, offset)
        struct.pack_into("<Q", output, position + 32, len(payload))
        if payload:
            if offset < len(output):
                output[offset:offset + len(payload)] = payload
            else:
                output.extend(b"\0" * (offset - len(output)))
                output.extend(payload)
    return bytes(output)


class IkernelStaticBuildTests(unittest.TestCase):
    def test_accepts_static_arm64_linux_elf(self) -> None:
        report = ikernel.inspect_static_aarch64_elf(elf64_aarch64())
        self.assertEqual(report["class"], "ELF64")
        self.assertEqual(report["machine"], "EM_AARCH64")
        self.assertFalse(report["pt_interp"])
        self.assertEqual(report["dt_needed"], [])

    def test_rejects_dynamic_interpreter(self) -> None:
        with self.assertRaisesRegex(ValueError, "PT_INTERP"):
            ikernel.inspect_static_aarch64_elf(elf64_aarch64([(3, 0, b"/lib/ld.so\0")]))

    def test_rejects_needed_shared_library(self) -> None:
        dynamic = struct.pack("<qQ", 1, 0) + struct.pack("<qQ", 0, 0)
        with self.assertRaisesRegex(ValueError, "DT_NEEDED"):
            ikernel.inspect_static_aarch64_elf(elf64_aarch64([(2, 0, dynamic)]))

    def test_rejects_non_arm64_and_non_64_bit_images(self) -> None:
        with self.assertRaisesRegex(ValueError, "AArch64"):
            ikernel.inspect_static_aarch64_elf(elf64_aarch64(machine=62))
        with self.assertRaisesRegex(ValueError, "ELF64"):
            ikernel.inspect_static_aarch64_elf(elf64_aarch64(elf_class=1))

    def test_rejects_out_of_bounds_program_headers(self) -> None:
        malformed = bytearray(elf64_aarch64())
        struct.pack_into("<Q", malformed, 32, 0x100000)
        with self.assertRaisesRegex(ValueError, "out of bounds"):
            ikernel.inspect_static_aarch64_elf(bytes(malformed))

    def test_source_and_toolchain_are_exactly_pinned(self) -> None:
        self.assertEqual(ikernel.IKERNEL_LOCK["commit"], "b534aa4ff51ad004a20562465ad694f84eb6ae03")
        self.assertEqual(ikernel.NDK_REVISION, "29.0.14206865")
        self.assertEqual(ikernel.ANDROID_API, 33)
        self.assertIn("static AArch64 Linux ELF", ikernel.IKERNEL_LOCK["runtime_target"])
        self.assertEqual(ikernel.IKERNEL_LOCK["toolchain_target"], "aarch64-linux-android")

    def test_resolve_ndk_uses_darwin_cmake_host_prebuilt(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            ndk = Path(temporary) / "ndk"
            toolchain = ndk / "build/cmake/android.toolchain.cmake"
            clang = ndk / (
                "toolchains/llvm/prebuilt/darwin-x86_64/bin/"
                "aarch64-linux-android33-clang++"
            )
            toolchain.parent.mkdir(parents=True)
            toolchain.write_text("fixture", encoding="utf-8")
            clang.parent.mkdir(parents=True)
            clang.write_text("fixture", encoding="utf-8")
            (ndk / "source.properties").write_text(
                f"Pkg.Revision = {ikernel.NDK_REVISION}\n", encoding="utf-8",
            )

            self.assertEqual(
                ikernel.resolve_ndk(ndk),
                (ndk.resolve(), ikernel.NDK_REVISION),
            )

    def test_panel_vsock_patch_is_limited_to_hostlink_and_cli(self) -> None:
        patch = ikernel.PANEL_PATCH.read_bytes()
        text = patch.decode("utf-8")
        paths = [
            line.split(" b/", 1)[1]
            for line in text.splitlines()
            if line.startswith("diff --git a/")
        ]
        self.assertEqual(paths, ["kernel/hostlink.cpp", "kernel/hostlink.h", "kernel/main.cpp"])
        for token in (
            "#include <linux/vm_sockets.h>",
            "sockaddr_vm address{};",
            "address.svm_family = AF_VSOCK;",
            "address.svm_cid = VMADDR_CID_ANY;",
            "int g_vsock_port = 0;",
            "listen_vsock(g_vsock_port, 4, \"panel\")",
            "poll(fds, 3, timeout)",
            "accept_link(fds[i].fd, i == 1, i == 2)",
            "--panel-vsock-port N",
            "--panel-vsock-port",
        ):
            self.assertIn(token, text)
        self.assertNotIn("kernel/signals.cpp", text)
        self.assertNotIn("kernel/codesign.cpp", text)

    def test_receipt_retains_idroid_metadata_only_signature_policy(self) -> None:
        self.assertEqual(ikernel.signature_policy_report(), {
            "guest_signature_verification": False,
            "apple_boot_authorization_required": False,
            "signature_policy": "skipped-idroid-parity",
        })
        with mock.patch.dict(ikernel.LOCK["ios_userspace"]["guest"], {
            "apple_boot_authorization_required": True,
        }, clear=False):
            with self.assertRaisesRegex(ikernel.BuildError, "metadata-only signature policy"):
                ikernel.signature_policy_report()


if __name__ == "__main__":
    unittest.main()
