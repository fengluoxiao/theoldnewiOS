#!/usr/bin/env python3
"""Source and ELF contracts for the iDroid fwprep Linux cross-build."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import re
import struct
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/firmware/fwprep_linux_build.py"
SPEC = importlib.util.spec_from_file_location("fwprep_linux_build", SCRIPT)
fwprep = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(fwprep)


def static_arm64_elf() -> bytes:
    data = bytearray(128)
    data[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HHI", data, 16, 2, 183, 1)
    struct.pack_into("<Q", data, 32, 64)
    struct.pack_into("<HHH", data, 52, 64, 56, 1)
    struct.pack_into("<I", data, 64, 1)  # PT_LOAD
    struct.pack_into("<Q", data, 72, 120)
    struct.pack_into("<Q", data, 80, 0x400000)
    struct.pack_into("<Q", data, 96, 8)
    struct.pack_into("<Q", data, 104, 8)
    data[120:128] = b"ARM64ELF"
    return bytes(data)


class FwprepLinuxBuildTests(unittest.TestCase):
    def test_target_is_static_linux_arm64(self) -> None:
        receipt = fwprep.inspect_static_linux_aarch64_elf(static_arm64_elf())
        self.assertEqual(receipt["machine"], "EM_AARCH64")
        self.assertEqual(receipt["target"], "aarch64-linux-musl")
        self.assertFalse(receipt["pt_interp"])
        self.assertEqual(receipt["dt_needed"], [])

    def test_rejects_dynamic_loader_and_non_arm64(self) -> None:
        dynamic = bytearray(static_arm64_elf())
        struct.pack_into("<I", dynamic, 64, 3)  # PT_INTERP
        with self.assertRaisesRegex(ValueError, "PT_INTERP"):
            fwprep.inspect_static_linux_aarch64_elf(bytes(dynamic))
        wrong = bytearray(static_arm64_elf())
        struct.pack_into("<H", wrong, 18, 62)  # x86_64
        with self.assertRaisesRegex(ValueError, "AArch64"):
            fwprep.inspect_static_linux_aarch64_elf(bytes(wrong))

    def test_patch_is_exact_and_pins_xr_22h401_alias(self) -> None:
        self.assertEqual(fwprep.sha256_file(fwprep.PATCH), fwprep.PATCH_SHA256)
        patch = fwprep.PATCH.read_text(encoding="utf-8")
        self.assertIn('"iPhone11,8-22H401": {ipswSize, systemImage, systemSize, cryptexImage, cryptexSize', patch)
        self.assertIn('"iPhone11,8-22H401"', patch)
        self.assertIn('quarantineBrokenPosters(root)', patch)
        self.assertIn('cannot quarantine broken Clock posters', patch)

    def test_patch_hunks_match_declared_line_counts(self) -> None:
        patch = fwprep.PATCH.read_text(encoding="utf-8").splitlines()
        hunk = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
        index = 0
        hunks = 0
        while index < len(patch):
            match = hunk.match(patch[index])
            if not match:
                index += 1
                continue
            old_expected = int(match.group(2) or "1")
            new_expected = int(match.group(4) or "1")
            old_count = 0
            new_count = 0
            index += 1
            while index < len(patch) and not patch[index].startswith(("diff --git ", "@@ ")):
                line = patch[index]
                if line.startswith((" ", "+")):
                    new_count += 1
                if line.startswith((" ", "-")):
                    old_count += 1
                index += 1
            self.assertEqual(
                (old_count, new_count),
                (old_expected, new_expected),
                f"hunk count mismatch at {match.group(0)}",
            )
            hunks += 1
        self.assertGreater(hunks, 0)

    def test_patch_checksum_is_stable_across_line_endings(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            patch_lf = Path(temporary) / "patch-lf"
            patch_crlf = Path(temporary) / "patch-crlf"
            content = b"diff --git a/file b/file\n+entry\n"
            patch_lf.write_bytes(content)
            patch_crlf.write_bytes(content.replace(b"\n", b"\r\n"))
            self.assertEqual(fwprep.sha256_file(patch_lf), fwprep.sha256_file(patch_crlf))

    def test_patch_application_ignores_enclosing_repository(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            build_root = Path(temporary) / "repo/build/fwprep-src"
            install = build_root / "tools/fwprep/install.go"
            install.parent.mkdir(parents=True)
            install.write_text('"iPhone11,8-22H401"', encoding="utf-8")
            with mock.patch.object(fwprep, "command") as run:
                fwprep.apply_source_patch(build_root)
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                self.assertEqual(call.kwargs["cwd"], build_root)
                ceilings = call.kwargs["env"]["GIT_CEILING_DIRECTORIES"].split(os.pathsep)
                self.assertIn(str(build_root.parent), ceilings)

    def test_patch_application_rejects_silently_ignored_patch(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            build_root = Path(temporary) / "fwprep-src"
            install = build_root / "tools/fwprep/install.go"
            install.parent.mkdir(parents=True)
            install.write_text('"iPhone11,8"', encoding="utf-8")
            with mock.patch.object(fwprep, "command"):
                with self.assertRaisesRegex(fwprep.BuildError, "did not apply"):
                    fwprep.apply_source_patch(build_root)

    def test_cross_build_never_selects_android_or_runs_guest(self) -> None:
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn('"GOOS": "linux"', source)
        self.assertIn('"GOARCH": "arm64"', source)
        self.assertIn('"CGO_ENABLED": "1"', source)
        self.assertIn("aarch64-linux-musl", source)
        self.assertIn("-extldflags=-static", source)
        self.assertIn('test_command = ["./with-apfs.sh", "test", "./..."]', source)
        self.assertNotIn('"GOOS": "android"', source)
        self.assertIn('"guest_execution_proven": False', source)
        self.assertIn('"ios_userspace_boot_proven": False', source)
        self.assertIn('"zlib"', source)

    def test_fwprep_tests_retry_only_apfs_detach_exit_16(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            mountpoint = Path(temporary) / "TestDMGVolumesAPFS123" / "001" / "mnt"
            failure = fwprep.BuildError(
                "Command failed: TestDMGVolumes/APFS: "
                f"hdiutil [detach -quiet {mountpoint}]: exit status 16")
            with (
                mock.patch.object(
                    fwprep, "command", side_effect=[failure, "", "ok"]) as run,
                mock.patch.object(fwprep.time, "sleep") as sleep,
            ):
                attempts = fwprep.run_fwprep_host_tests(Path(temporary), {})
            self.assertEqual(attempts, 2)
            self.assertEqual(run.call_count, 3)
            self.assertEqual(run.call_args_list[1].args[0], [
                "hdiutil", "detach", "-quiet", "-force", mountpoint.resolve(),
            ])
            sleep.assert_called_once_with(2)

    def test_fwprep_tests_do_not_retry_other_failures(self) -> None:
        failure = fwprep.BuildError("Command failed: unrelated test failure")
        with mock.patch.object(fwprep, "command", side_effect=failure) as run:
            with self.assertRaisesRegex(fwprep.BuildError, "unrelated test failure"):
                fwprep.run_fwprep_host_tests(Path("/tmp/fwprep"), {})
        run.assert_called_once()

    def test_zlib_source_is_pinned_for_static_musl_cgo(self) -> None:
        self.assertEqual(fwprep.ZLIB["version"], "1.3.2")
        self.assertEqual(
            fwprep.ZLIB["commit"],
            "da607da739fa6047df13e66a2af6b8bec7c2a498",
        )
        self.assertIn("static AArch64 Linux/musl", fwprep.ZLIB["target"])

    def test_receipt_skips_guest_and_boot_signature_verification(self) -> None:
        self.assertEqual(fwprep.signature_policy_report(), {
            "guest_signature_verification": False,
            "apple_boot_authorization_required": False,
            "signature_policy": "skipped-idroid-parity",
        })
        with mock.patch.dict(fwprep.LOCK["ios_userspace"]["guest"], {
            "guest_signature_verification": True,
        }, clear=False):
            with self.assertRaisesRegex(fwprep.BuildError, "metadata-only signature policy"):
                fwprep.signature_policy_report()


if __name__ == "__main__":
    unittest.main()
