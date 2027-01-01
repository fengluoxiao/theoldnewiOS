#!/usr/bin/env python3
"""Offline contracts for embedding the pinned iDroidmony JIT runtime."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "oldnew_idroidmony_build_contract", ROOT / "scripts/firmware/build.py"
)
BUILD = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(BUILD)


class IDroidmonyBuildContractTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.source = self.base / "idroidmony"
        self.source.mkdir()
        self.framework = self.base / "machine.framework"
        self.framework.mkdir()
        (self.framework / "machine").write_bytes(b"fixture")
        (self.framework / "Info.plist").write_bytes(b"fixture")
        self.framework_receipt = self.base / "framework.json"
        self.kernel_receipt = self.base / "kernel.json"
        self.manifest = {
            "artifacts": {
                "kernelSha256": "a" * 64,
                "kernelBytes": 4096,
            }
        }
        lock = BUILD.LOCK["ios_userspace"]["idroidmony"]
        self.engine_files = {
            "ios/engine/engine.sh": lock["engine"]["script_sha256"],
            "ios/engine/engine.patch": lock["engine"]["patch_sha256"],
            "ios/engine/board.h": lock["engine"]["board_header_sha256"],
            "ios/engine/venus.patch": lock["engine"]["venus_patch_sha256"],
            "ios/engine/venus_config.h": lock["engine"]["venus_config_sha256"],
        }
        self.kernel_files = {
            "ios/guest/kernel.patch": lock["linux"]["kernel_patch_sha256"],
            "ios/guest/kernel.config": lock["linux"]["kernel_config_sha256"],
            "ios/guest/slow.c": lock["linux"]["slow_clock_sha256"],
        }
        self.engine = SimpleNamespace(
            verify_source=mock.Mock(return_value={
                "commit": BUILD.LOCK["ios_userspace"]["idroidmony"]["commit"],
                "files": self.engine_files,
            }),
            validate_framework=mock.Mock(return_value={
                "framework_name": "machine.framework",
                "binary_sha256": "4" * 64,
                "macho": {
                    "exports": list(BUILD.IDROIDMONTY_EXPORTS),
                },
            }),
        )
        self.kernel = SimpleNamespace(
            verify_source=mock.Mock(return_value={
                "commit": BUILD.LOCK["ios_userspace"]["idroidmony"]["commit"],
                "files": self.kernel_files,
            }),
        )
        self.write_receipts()

    def write_receipts(self) -> None:
        lock = BUILD.LOCK["ios_userspace"]["idroidmony"]
        framework_report = {
            "schema": 1,
            "framework_built": True,
            "guest_executed": False,
            "guest_execution_proven": False,
            "ios_userspace_booted": False,
            "source_repository": lock["repository"],
            "source_commit": lock["commit"],
            "engine_tree_git_sha1": lock["engine_tree_git_sha1"],
            "local_patch": {
                "path": lock["engine"]["local_patch"],
                "sha256": lock["engine"]["local_patch_sha256"],
                "changed_files": sorted(
                    lock["engine"]["local_patch_changed_files"]
                ),
            },
            "source_files": self.engine_files,
            "framework": self.engine.validate_framework.return_value,
            "upstream": {
                "windowsios": {"commit": lock["engine"]["windowsios_commit"]},
                "virglrenderer": {"commit": lock["engine"]["virglrenderer_commit"]},
            },
            "build": {
                "runner": "xcode-27",
                "arch": "arm64",
                "xcode": "27.1",
                "iphoneos_sdk": "27.0",
            },
        }
        kernel_report = {
            "schema": 1,
            "kernel_built": True,
            "guest_executed": False,
            "guest_execution_proven": False,
            "source_commit": lock["commit"],
            "source_files": self.kernel_files,
            "linux": {
                "version": lock["linux"]["version"],
                "url": lock["linux"]["url"],
                "sha256": lock["linux"]["sha256"],
            },
            "kernel_patch": {"sha256": lock["linux"]["kernel_patch_sha256"]},
            "kernel_config": {"sha256": lock["linux"]["kernel_config_sha256"]},
            "slow_clock": {"sha256": lock["linux"]["slow_clock_sha256"]},
            "build": {"runner": "xcode-27", "arch": "arm64", "llvm": "1"},
            "image": {
                "name": "Image",
                "magic": "0x644d5241",
                "sha256": self.manifest["artifacts"]["kernelSha256"],
                "size_bytes": self.manifest["artifacts"]["kernelBytes"],
            },
        }
        self.framework_receipt.write_text(
            json.dumps(framework_report, sort_keys=True), encoding="utf-8"
        )
        self.kernel_receipt.write_text(
            json.dumps(kernel_report, sort_keys=True), encoding="utf-8"
        )

    def validate(self):
        with mock.patch.object(
            BUILD, "_load_firmware_module", side_effect=(self.engine, self.kernel)
        ), mock.patch.object(BUILD, "run", return_value=""):
            return BUILD.validate_idroidmony_engine_inputs(
                self.source,
                self.framework,
                self.framework_receipt,
                self.kernel_receipt,
                self.manifest,
            )

    def test_accepts_complete_pinned_framework_and_kernel_receipts(self) -> None:
        result = self.validate()
        self.assertEqual(
            result["source_commit"],
            BUILD.LOCK["ios_userspace"]["idroidmony"]["commit"],
        )
        self.assertEqual(result["binary_sha256"], "4" * 64)
        self.assertEqual(result["kernel_image_sha256"], "a" * 64)
        self.assertEqual(result["kernel_image_bytes"], 4096)
        self.assertEqual(
            result["framework_receipt_sha256"],
            hashlib.sha256(self.framework_receipt.read_bytes()).hexdigest(),
        )
        self.assertEqual(
            result["kernel_receipt_sha256"],
            hashlib.sha256(self.kernel_receipt.read_bytes()).hexdigest(),
        )

    def test_rejects_dirty_source_and_kernel_manifest_mismatch(self) -> None:
        with mock.patch.object(
            BUILD, "_load_firmware_module", side_effect=(self.engine, self.kernel)
        ), mock.patch.object(BUILD, "run", return_value=" M ios/engine/board.c\n"):
            with self.assertRaisesRegex(RuntimeError, "reviewed clean runtime pin"):
                BUILD.validate_idroidmony_engine_inputs(
                    self.source,
                    self.framework,
                    self.framework_receipt,
                    self.kernel_receipt,
                    self.manifest,
                )
        self.manifest["artifacts"]["kernelSha256"] = "9" * 64
        with self.assertRaisesRegex(RuntimeError, "kernel receipt does not match"):
            self.validate()

    def test_rejects_receipt_that_claims_guest_execution_or_wrong_sdk(self) -> None:
        report = json.loads(self.framework_receipt.read_text(encoding="utf-8"))
        report["guest_execution_proven"] = True
        self.framework_receipt.write_text(json.dumps(report), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "framework receipt is incomplete"):
            self.validate()

        self.write_receipts()
        report = json.loads(self.framework_receipt.read_text(encoding="utf-8"))
        report["local_patch"]["sha256"] = "0" * 64
        self.framework_receipt.write_text(json.dumps(report), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "framework receipt is incomplete"):
            self.validate()

        self.write_receipts()
        report = json.loads(self.framework_receipt.read_text(encoding="utf-8"))
        report["build"]["iphoneos_sdk"] = "26.4"
        self.framework_receipt.write_text(json.dumps(report), encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "framework receipt is incomplete"):
            self.validate()

    def test_old_package_build_still_compiles_runtime_for_existing_main_call(self) -> None:
        source = (ROOT / "scripts/firmware/build.py").read_text(encoding="utf-8")
        self.assertIn(
            "if kernarium_linux_input else ()),\n        ):",
            source,
        )
        self.assertNotIn(
            "if kernarium_linux_input.get('idroidmony') else ()),",
            source,
        )
        self.assertIn("firmware/ios/IDroidmonyRuntime.mm", source)


if __name__ == "__main__":
    unittest.main()
