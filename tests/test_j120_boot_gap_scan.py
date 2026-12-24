from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts/firmware"))
import j120_boot_gap_scan as scanner


class J120BootGapScanTests(unittest.TestCase):
    def test_real_source_reports_all_known_blockers(self):
        qemu = Path(r"D:/OldNewiOS/outputs/firmware-research/qemu-vphone")
        if not qemu.is_dir():
            self.skipTest("pinned qemu-vphone checkout is not present")
        fixture = Path(
            r"D:/OldNewiOS/outputs/firmware-research/"
            r"j120-native-work-20261225-v4/qemu-smoke-wdt-v4/"
            r"native-fixture-run-receipt.json"
        )
        report = scanner.scan(ROOT, qemu, fixture if fixture.is_file() else None)
        ids = {entry["id"] for entry in report["blockers"]}
        self.assertFalse(report["launchAllowed"])
        self.assertFalse(report["appleBootAuthorizationVerified"])
        self.assertFalse(report["springBoardVisible"])
        self.assertIn("modern-backend-explicit-reject", ids)
        self.assertIn("boot-authorization-not-consumed", ids)
        self.assertIn("no-j120-t8011-machine", ids)
        self.assertIn("no-apple-iboot-kernel-handoff", ids)
        self.assertIn("no-xnu-launchd", ids)
        self.assertIn("no-springboard", ids)
        self.assertIn("no-consumed-guest-touch", ids)
        if fixture.is_file():
            self.assertEqual(report["capabilities"]["j120MachineModel"], "absent")
            self.assertEqual(report["capabilities"]["appleRootVerifier"], "absent")
            if report["capabilities"]["fixtureReceiptBinding"] == "bound":
                self.assertIn("only-generic-peripheral-fixture", ids)
                self.assertEqual(report["capabilities"]["fixtureRun"], "fixture_only")
            else:
                self.assertIn("fixture-receipt-unbound", ids)

    def test_scanner_never_treats_fixture_names_as_a_real_board(self):
        with tempfile.TemporaryDirectory(prefix="onfw-j120-gap-") as name:
            qemu = Path(name)
            board = qemu / "hw/arm/apple-silicon"
            board.mkdir(parents=True)
            (board / "j120-peripheral-probe.c").write_text(
                "/* generic Cortex-A57 fixture */\n", encoding="utf-8"
            )
            (board / "meson.build").write_text(
                "arm_ss.add(files('j120-peripheral-probe.c'))\n", encoding="utf-8"
            )
            (qemu / "hw/arm/Kconfig").parent.mkdir(parents=True, exist_ok=True)
            (qemu / "hw/arm/Kconfig").write_text("config J120_PERIPHERAL_PROBE\n", encoding="utf-8")
            report = scanner.scan(ROOT, qemu)
            ids = {entry["id"] for entry in report["blockers"]}
            self.assertIn("no-j120-t8011-machine", ids)
            self.assertEqual(report["capabilities"]["j120MachineModel"], "fixture_only")
            self.assertFalse(report["releaseEligible"])

    def test_registered_peripheral_probe_is_still_fixture_only(self):
        with tempfile.TemporaryDirectory(prefix="onfw-j120-registered-probe-") as name:
            qemu = Path(name)
            board = qemu / "hw/arm/apple-silicon"
            board.mkdir(parents=True)
            (board / "j120-peripheral-probe.c").write_text(
                'static const char *compatible = "arm-io,t8011";\n'
                'DEFINE_MACHINE("j120-peripheral-probe", j120_probe_init)\n',
                encoding="utf-8",
            )
            (board / "meson.build").write_text(
                "arm_ss.add(files('j120-peripheral-probe.c'))\n", encoding="utf-8"
            )
            report = scanner.scan(ROOT, qemu)
            ids = {entry["id"] for entry in report["blockers"]}
            self.assertIn("no-j120-t8011-machine", ids)
            self.assertEqual(report["capabilities"]["j120MachineModel"], "fixture_only")

    def test_comments_cannot_announce_a_machine(self):
        with tempfile.TemporaryDirectory(prefix="onfw-j120-comments-") as name:
            qemu = Path(name)
            board = qemu / "hw/arm/apple-silicon"
            board.mkdir(parents=True)
            (board / "placeholder.c").write_text(
                "/* TODO: add T8011 j120ap machine */\n", encoding="utf-8"
            )
            (board / "meson.build").write_text(
                "# T8011 j120ap TODO\n", encoding="utf-8"
            )
            report = scanner.scan(ROOT, qemu)
            ids = {entry["id"] for entry in report["blockers"]}
            self.assertIn("no-j120-t8011-machine", ids)
            self.assertEqual(report["capabilities"]["j120MachineModel"], "absent")

    def test_comments_cannot_announce_modern_rejection(self):
        fake = (
            "// ONFModernIsStockIPadOS17(manifest) no matching j120ap/T8011 "
            "QEMU device; return nil;\n"
        )
        self.assertFalse(scanner._modern_stock_gate_is_explicit(fake))

    def test_real_source_evidence_is_not_downgraded_by_fixture_receipt(self):
        with tempfile.TemporaryDirectory(prefix="onfw-j120-real-and-fixture-") as name:
            root = Path(name)
            board = root / "hw/arm/apple-silicon"
            board.mkdir(parents=True)
            (board / "j120.c").write_text(
                'static const char *cpu = "t8011";\n'
                'DEFINE_MACHINE("j120", j120_init)\n', encoding="utf-8"
            )
            (board / "meson.build").write_text(
                "specific_ss.add(files('j120.c'))\n", encoding="utf-8"
            )
            receipt = root / "receipt.json"
            receipt.write_text(json.dumps({
                "guestCpuModel": "generic Cortex-A57",
                "guestVcpuRun": False,
                "appleFirmwareLoaded": False,
                "appleBootAuthorization": False,
                "signatureChecksModified": False,
                "springBoardVisible": False,
                "guestTouchRoundTrip": False,
            }), encoding="utf-8")
            report = scanner.scan(ROOT, root, receipt)
            ids = {entry["id"] for entry in report["blockers"]}
            self.assertEqual(report["capabilities"]["j120MachineModel"], "present_unverified")
            self.assertIn("fixture-receipt-unbound", ids)
            self.assertNotIn("only-generic-peripheral-fixture", ids)

    def test_conflicting_receipt_and_missing_boot_input_stay_unverified(self):
        with tempfile.TemporaryDirectory(prefix="onfw-j120-conflict-") as name:
            root = Path(name)
            receipt = root / "receipt.json"
            receipt.write_text(json.dumps({
                "guestCpuModel": "generic Cortex-A57",
                "guestVcpuRun": False,
                "appleFirmwareLoaded": True,
                "appleBootAuthorization": False,
                "springBoardVisible": False,
                "guestTouchRoundTrip": False,
            }), encoding="utf-8")
            report = scanner.scan(ROOT, fixture_receipt=receipt,
                                  boot_input=root / "does-not-exist")
            ids = {entry["id"] for entry in report["blockers"]}
            self.assertIn("fixture-receipt-conflict", ids)
            self.assertIn("boot-inputs-unreadable", ids)
            self.assertEqual(report["capabilities"]["appleRootVerifier"], "absent")
            self.assertEqual(report["capabilities"]["firmwareInputs"], "missing")

    def test_json_round_trip_keeps_fail_closed_fields(self):
        report = scanner.scan(ROOT)
        round_trip = json.loads(json.dumps(report))
        for key in ("launchAllowed", "appleBootAuthorizationVerified",
                    "guestBootVerified", "springBoardVisible",
                    "guestTouchRoundTrip", "releaseEligible"):
            self.assertIs(round_trip[key], False)

    def test_bound_dart_mapper_receipt_is_observation_only(self):
        dart = Path(
            r"D:/OldNewiOS/outputs/firmware-research/"
            r"j120-native-work-20261225-v4/qemu-smoke-dart-mapper-v1/"
            r"native-fixture-receipt.json"
        )
        if not dart.is_file():
            self.skipTest("native DART fixture artifacts are not present")
        report = scanner.scan(ROOT, dart_receipt=dart)
        self.assertEqual(report["capabilities"]["dartMapperFixture"], "fixture_only")
        self.assertEqual(report["capabilities"]["dartMapperReceiptBinding"], "bound")
        self.assertFalse(report["releaseEligible"])
        self.assertFalse(report["springBoardVisible"])
        self.assertFalse(report["guestTouchRoundTrip"])
        self.assertIn("dart-mapper-fixture-is-peripheral-only",
                      {entry["id"] for entry in report["observations"]})

    def test_unbound_dart_mapper_receipt_blocks_with_explicit_reason(self):
        with tempfile.TemporaryDirectory(prefix="onfw-dart-gap-") as name:
            receipt = Path(name) / "native-fixture-receipt.json"
            receipt.write_text("{}", encoding="utf-8")
            report = scanner.scan(ROOT, dart_receipt=receipt)
            self.assertEqual(report["capabilities"]["dartMapperFixture"], "unverified")
            self.assertIn("dart-fixture-receipt-unbound",
                          {entry["id"] for entry in report["blockers"]})


if __name__ == "__main__":
    unittest.main()
