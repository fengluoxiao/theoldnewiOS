"""Contracts for the pinned UniXNU-qemu ten-finger VirtIO input patch."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/firmware/patch_unixnu_multitouch.py"
FIXTURE = ROOT / "tests/fixtures/unixnu-qemu-97b75b1-VirtioInput.cpp"


def load_patch_module():
    spec = importlib.util.spec_from_file_location("patch_unixnu_multitouch", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PATCH = load_patch_module()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class UnixnuMultitouchPatchTests(unittest.TestCase):
    def make_tree(self) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        temporary = tempfile.TemporaryDirectory(prefix="oldnewios-unixnu-mt-")
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name) / "UniXNU-qemu"
        target = root / "package" / "VirtioInput.cpp"
        target.parent.mkdir(parents=True)
        shutil.copyfile(FIXTURE, target)
        return temporary, root

    def test_pinned_fixture_and_patch_hashes_are_exact(self):
        self.assertEqual(sha256(FIXTURE), PATCH.UPSTREAM_SHA256)
        source = FIXTURE.read_text(encoding="utf-8")
        patched, report = PATCH.transform_source(source)
        encoded = patched.encode("utf-8")
        self.assertEqual(hashlib.sha256(encoded).hexdigest(), PATCH.PATCHED_SHA256)
        self.assertEqual(report["patched_sha256"], PATCH.PATCHED_SHA256)
        self.assertEqual(report["patched_bytes"], len(encoded))
        self.assertNotIn("\r\n", patched)

    def test_directory_apply_is_idempotent_and_cli_report_is_truthful(self):
        _, root = self.make_tree()
        target = root / "package" / "VirtioInput.cpp"
        report_path = root / "evidence" / "multitouch-patch.json"

        first = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--source",
                str(root),
                "--report",
                str(report_path),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        first_report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(first_report["status"], "patched")
        self.assertEqual(first_report["before_sha256"], PATCH.UPSTREAM_SHA256)
        self.assertEqual(first_report["after_sha256"], PATCH.PATCHED_SHA256)
        self.assertTrue(first_report["changed"])
        self.assertFalse(first_report["native_build_verified"])
        self.assertFalse(first_report["guest_boot_verified"])
        self.assertEqual(Path(first_report["output"]), target.resolve())
        self.assertEqual(sha256(target), PATCH.PATCHED_SHA256)
        patched_bytes = target.read_bytes()

        second = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--source",
                str(root),
                "--report",
                str(report_path),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(second.returncode, 0, second.stderr)
        second_report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(second_report["status"], "already-patched")
        self.assertEqual(second_report["before_sha256"], PATCH.PATCHED_SHA256)
        self.assertEqual(second_report["after_sha256"], PATCH.PATCHED_SHA256)
        self.assertFalse(second_report["changed"])
        self.assertEqual(target.read_bytes(), patched_bytes)

    def test_check_mode_reports_without_modifying_source(self):
        _, root = self.make_tree()
        target = root / "package" / "VirtioInput.cpp"
        output = root / "patched.cpp"
        report = PATCH.apply(root, output=output, check=True)
        self.assertEqual(report["status"], "would-patch")
        self.assertFalse(report["changed"])
        self.assertEqual(report["after_sha256"], PATCH.PATCHED_SHA256)
        self.assertEqual(sha256(target), PATCH.UPSTREAM_SHA256)
        self.assertFalse(output.exists())

    def test_unknown_upstream_is_rejected_without_writing(self):
        _, root = self.make_tree()
        target = root / "package" / "VirtioInput.cpp"
        original = target.read_bytes()
        target.write_bytes(original.replace(b"kQueueSize = 64;", b"kQueueSize = 65;", 1))
        tampered = target.read_bytes()
        with self.assertRaisesRegex(ValueError, "is not pinned upstream"):
            PATCH.apply(root)
        self.assertEqual(target.read_bytes(), tampered)

    def test_already_patched_content_must_match_pinned_hash(self):
        patched, _ = PATCH.transform_source(FIXTURE.read_text(encoding="utf-8"))
        _, root = self.make_tree()
        target = root / "package" / "VirtioInput.cpp"
        target.write_text(patched + "\n", encoding="utf-8", newline="\n")
        drifted = target.read_bytes()
        with self.assertRaisesRegex(ValueError, "contains the patch marker"):
            PATCH.apply(root)
        self.assertEqual(target.read_bytes(), drifted)

    def test_static_audit_rejects_missing_generic_capabilities(self):
        patched, _ = PATCH.transform_source(FIXTURE.read_text(encoding="utf-8"))
        mutations = (
            (
                "constexpr unsigned kMaxFingers = 10;",
                "constexpr unsigned kMaxFingers = 4;",
                "ten_contact_limit",
            ),
            (
                "if (active || touching) publish();",
                "if (active) publish();",
                "final_empty_frame",
            ),
            (
                "kKeyHome = 102, kKeyF1 = 59",
                "kKeyHome = 0, kKeyF1 = 0",
                "home_key",
            ),
            (
                "native_touch_ids[0] = 1;",
                "native_touch_ids[0] = 2;",
                "single_finger_compat",
            ),
            (
                "native_touch_count = count;",
                "native_touch_count = 1;",
                "no_fixed_single_count",
            ),
        )
        for old, new, failed_audit_name in mutations:
            with self.subTest(old=old):
                self.assertIn(old, patched)
                broken = patched.replace(old, new, 1)
                with self.assertRaisesRegex(ValueError, "static audit") as caught:
                    PATCH.audit_patched_text(broken)
                self.assertIn(failed_audit_name, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
