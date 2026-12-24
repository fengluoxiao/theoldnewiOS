"""Offline tests for the conservative J120 capability gate."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / "scripts/firmware"))
import generate_j120_capability_manifest as manifest


class J120CapabilityManifestTests(unittest.TestCase):
    def test_fixture_nodes_are_the_only_validated_nodes(self):
        with tempfile.TemporaryDirectory() as temp:
            qemu = Path(temp) / "qemu"
            for source in (
                "hw/intc/apple_aic.c",
                "hw/intc/apple-aic-timebase.c",
                "hw/watchdog/apple_wdt.c",
                "hw/char/apple_uart.c",
                "hw/arm/apple-silicon/dart.c",
            ):
                path = qemu / source
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("fixture source\n", encoding="utf-8")
            self.assertEqual(
                manifest.classify_node(
                    {"path": "/device-tree/arm-io/aic", "compatible": ["aic,1"]}, qemu
                )["status"],
                "validated_fixture",
            )
            self.assertEqual(
                manifest.classify_node(
                    {"path": "/device-tree/arm-io/dart-disp0", "compatible": ["dart,t8011"]}, qemu
                )["status"],
                "source_present_needs_t8011_validation",
            )
            self.assertEqual(
                manifest.classify_node(
                    {"path": "/device-tree/arm-io/pmgr", "compatible": ["pmgr1,t8011"]}, qemu
                )["status"],
                "missing_t8011_model",
            )

    def test_generate_keeps_launch_gate_blocked_when_receipt_is_fixture_only(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            audit = root / "audit.json"
            receipt = root / "receipt.json"
            qemu = root / "qemu"
            (qemu / "hw/intc").mkdir(parents=True)
            (qemu / "hw/intc/apple_aic.c").write_text("source", encoding="utf-8")
            audit.write_text(json.dumps({
                "inputs": {"decoded": {"sha256": "dt-hash"}},
                "selected_boot_hardware_nodes": [
                    {"path": "/device-tree/arm-io/aic", "compatible": ["aic,1"]},
                    {"path": "/device-tree/cpus/cpu0", "compatible": ["apple,hurricane-zephyr", "ARM,v8"]},
                ],
            }), encoding="utf-8")
            receipt.write_text(json.dumps({
                "qemuSourcePin": "pin",
                "appleBootAuthorization": False,
                "guestVcpuRun": False,
                "springBoardVisible": False,
                "guestTouchRoundTrip": False,
                "nativeFixtureCompiled": True,
                "nativeFixtureExecuted": True,
                "machineList": ["j120-peripheral-probe (generic Cortex-A57)"],
                "qomRealized": ["Apple AIC"],
                "mmioChecked": ["AIC IRQ routing"],
            }), encoding="utf-8")
            result = manifest.generate(audit, qemu, receipt)
            self.assertEqual(result["launch_gate"]["status"], "blocked")
            self.assertFalse(result["launch_gate"]["springBoardVisible"])
            self.assertIn("no T8011/J120 machine is registered in the pinned QEMU", result["launch_gate"]["reasons"])
            self.assertEqual(result["nodes"][1]["status"], "missing_hurricane_cpu")


if __name__ == "__main__":
    unittest.main()
