from __future__ import annotations

import importlib.util
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
VERIFY_PATH = ROOT / "scripts/firmware/verify.py"
WORKFLOW = ROOT / ".github/workflows/firmware-public-package.yml"
BUILD_PATH = ROOT / "scripts/firmware/build.py"


def load_verifier():
    spec = importlib.util.spec_from_file_location("aarch64_package_verify", VERIFY_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import {VERIFY_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_builder():
    firmware_scripts = str(ROOT / "scripts/firmware")
    if firmware_scripts not in sys.path:
        sys.path.insert(0, firmware_scripts)
    spec = importlib.util.spec_from_file_location("aarch64_package_builder", BUILD_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import {BUILD_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_device_dylib(platform: int = 2, minimum: int = 16,
                      sdk: int = 27, exports: tuple[str, ...] | None = None,
                      signed: bool = True) -> bytes:
    verifier = load_verifier()
    exports = exports if exports is not None else verifier.REQUIRED_AARCH64_EXPORTS
    names = b"\0" + b"".join(("_" + name).encode() + b"\0" for name in exports)
    symbols = bytearray()
    offset = 1
    for name in exports:
        symbols.extend(struct.pack("<IBBHQ", offset, 0x0f, 1, 0, 1))
        offset += len(("_" + name).encode()) + 1
    command_size = 24 + (16 if signed else 0) + 24
    symbol_offset = 32 + command_size
    string_offset = symbol_offset + len(symbols)
    signature_offset = string_offset + len(names)
    commands = struct.pack("<6I", 0x32, 24, platform, minimum << 16, sdk << 16, 0)
    if signed:
        commands += struct.pack("<4I", 0x1d, 16, signature_offset, 12)
    commands += struct.pack("<6I", 0x2, 24, symbol_offset, len(exports), string_offset, len(names))
    header = struct.pack("<8I", 0xfeedfacf, 0x0100000c, 0, 6,
                         3 if signed else 2, len(commands), 0, 0)
    signature = struct.pack(">3I", 0xfade0cc0, 12, 0)
    return header + commands + bytes(symbols) + names + (signature if signed else b"")


class AArch64PackageValidationTests(unittest.TestCase):
    def setUp(self):
        self.verify = load_verifier()

    def test_accepts_device_dylib_signature_command_and_full_host_abi(self):
        result = self.verify.inspect_aarch64_dylib(make_device_dylib())
        self.assertEqual(result["platform"], 2)
        self.assertEqual(result["minimum_ios_major"], 16)
        self.assertEqual(result["sdk_major"], 27)
        self.assertIn("qemu_ios_ui_pause", result["exports"])
        self.assertIn("qemu_ios_ui_resume", result["exports"])
        self.assertTrue(result["code_signature_command_present"])

    def test_pre_codesign_packaging_accepts_unsigned_structure_but_ipa_gate_rejects_it(self):
        unsigned = make_device_dylib(signed=False)
        pre_sign = self.verify.inspect_aarch64_dylib(unsigned, require_signature=False)
        self.assertFalse(pre_sign["code_signature_command_present"])
        with self.assertRaisesRegex(ValueError, "not signed"):
            self.verify.inspect_aarch64_dylib(unsigned)

    def test_rejects_simulator_and_non_ios_platforms(self):
        for platform in (1, 7, 12):
            with self.subTest(platform=platform):
                with self.assertRaisesRegex(ValueError, "device platform"):
                    self.verify.inspect_aarch64_dylib(make_device_dylib(platform=platform))

    def test_rejects_newer_than_host_deployment_target(self):
        with self.assertRaisesRegex(ValueError, "iOS 16..27"):
            self.verify.inspect_aarch64_dylib(make_device_dylib(minimum=28))

    def test_rejects_missing_mandatory_pause_or_resume_exports(self):
        exports = tuple(name for name in self.verify.REQUIRED_AARCH64_EXPORTS
                        if name != "qemu_ios_ui_resume")
        with self.assertRaisesRegex(ValueError, "qemu_ios_ui_resume"):
            self.verify.inspect_aarch64_dylib(make_device_dylib(exports=exports))

    def test_public_workflow_builds_from_pinned_source_in_the_same_job(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("include_modern_aarch64:", text)
        self.assertIn("default: false", text)
        self.assertIn("aarch64_ios_device_build.py", text)
        self.assertIn("aarch64_ios_embed.py", text)
        self.assertIn("OLDNEW_INCLUDE_AARCH64=1", text)
        self.assertNotIn("download-artifact@", text)
        self.assertIn("runs-on: xcode-27", text)

    def test_public_workflow_uploads_ipa_only_after_success_and_keeps_failure_logs_separate(self):
        text = WORKFLOW.read_text(encoding="utf-8")
        success_upload = text.split("- name: Upload validated IPA and build evidence", 1)[1].split(
            "- name:", 1
        )[0]
        failure_upload = text.split("- name: Upload failure diagnostics without IPA", 1)[1]

        self.assertIn("if: success()", success_upload)
        self.assertIn("dist/firmware/OldNewFirmware.ipa\n", success_upload)
        self.assertIn("dist/firmware/OldNewFirmware.ipa.sha256\n", success_upload)
        self.assertIn("if: failure()", failure_upload)
        self.assertIn("firmware-public-build.log", failure_upload)
        self.assertIn("aarch64-ios-device-build.log", failure_upload)
        self.assertNotIn(".ipa", failure_upload)

    def test_packager_rejects_external_artifact_path_injection(self):
        builder = load_builder()
        with patch.dict(os.environ, {"OLDNEW_AARCH64_DYLIB": "C:/Downloads/untrusted.dylib"}):
            with self.assertRaisesRegex(RuntimeError, "not accepted"):
                builder.validate_internal_aarch64_backend(False)

    def test_packager_binds_dylib_to_same_run_receipts_and_pinned_qemu(self):
        builder = load_builder()
        with tempfile.TemporaryDirectory(prefix="oldnewios-internal-aarch64-") as name:
            root = Path(name)
            backend = root / "build/aarch64-ios-device"
            evidence = backend / "evidence"
            evidence.mkdir(parents=True)
            dylib = backend / "libAArch64System.dylib"
            # The relinker emits the dylib before build.py signs app members.
            data = make_device_dylib(signed=False)
            dylib.write_bytes(data)
            embed = {
                "schema": 1,
                "output": {"sha256": hashlib.sha256(data).hexdigest()},
                "exports_verified": list(self.verify.REQUIRED_AARCH64_EXPORTS),
                "macho": {"platform": 2, "filetype": "MH_DYLIB"},
                "guest_execution": False,
                "ios_boot": False,
            }
            (backend / "aarch64-ios-embed.json").write_text(json.dumps(embed), encoding="utf-8")
            (evidence / "aarch64-ios-device-build.json").write_text(json.dumps({
                "target_kind": "device", "target": "arm64-apple-ios16.0",
                "qemu_commit": builder.LOCK["modern_aarch64_qemu"]["commit"],
                "acceleration_config": {"backend": "tcg-jit"},
                "guest_execution": False, "ios_boot": False,
            }), encoding="utf-8")
            with patch.object(builder, "ROOT", root):
                result = builder.validate_internal_aarch64_backend(True)
            self.assertEqual(result["path"], dylib)
            self.assertEqual(result["macho"]["platform"], 2)
            self.assertFalse(result["macho"]["code_signature_command_present"])
            self.assertEqual(result["qemu_commit"], builder.LOCK["modern_aarch64_qemu"]["commit"])


if __name__ == "__main__":
    unittest.main()
