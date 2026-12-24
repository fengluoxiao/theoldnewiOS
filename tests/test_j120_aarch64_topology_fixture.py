#!/usr/bin/env python3
"""Windows/offline tests for the authored generic AArch64 topology fixture."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1] / "scripts" / "firmware"
SPEC = importlib.util.spec_from_file_location("j120_topology_fixture", ROOT / "j120_aarch64_topology_fixture.py")
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class J120AArch64TopologyTests(unittest.TestCase):
    def test_fixture_receipt_passes_against_decoded_j120_dt(self):
        dt = Path(r"D:/OldNewiOS/outputs/firmware-research/j120ap-buildmanifest-range-20261224/j120ap-device-tree.dtb")
        if not dt.is_file():
            self.skipTest("decoded J120 DeviceTree is not present")
        receipt = MODULE.run_fixture(dt)
        self.assertTrue(receipt["result"]["passed"])
        self.assertEqual(receipt["evidence"]["logicalIds"], [0, 1, 2])
        self.assertEqual(receipt["evidence"]["dtStates"], ["running", "waiting", "waiting"])
        self.assertFalse(receipt["result"]["guestExecution"])
        self.assertFalse(receipt["result"]["cpuidModelled"])

    def test_wrong_index_and_affinity_are_non_mutating(self):
        nodes = [
            {"cpu_id": 0, "state": "running"},
            {"cpu_id": 1, "state": "waiting"},
            {"cpu_id": 2, "state": "waiting"},
        ]
        topology = MODULE.Topology.from_nodes(nodes)
        snapshot = [(cpu.state, cpu.executed, cpu.release_count) for cpu in topology.cpus]
        self.assertEqual(topology.release_secondary(7, 7)[0], False)
        self.assertEqual(topology.release_secondary(1, 2)[0], False)
        self.assertEqual(snapshot, [(cpu.state, cpu.executed, cpu.release_count) for cpu in topology.cpus])
        self.assertEqual(topology.execute(1, 1)[0], False)
        self.assertEqual(snapshot, [(cpu.state, cpu.executed, cpu.release_count) for cpu in topology.cpus])

    def test_exact_release_is_required_for_execution(self):
        topology = MODULE.Topology.from_nodes([
            {"cpu_id": 0, "state": "running"},
            {"cpu_id": 1, "state": "waiting"},
            {"cpu_id": 2, "state": "waiting"},
        ])
        self.assertEqual(topology.execute(2, 2)[0], False)
        self.assertEqual(topology.release_secondary(2, 1)[0], False)
        self.assertEqual(topology.release_secondary(2, 2), (True, "released"))
        self.assertEqual(topology.execute(2, 2), (True, "executed"))
        self.assertEqual(topology.cpus[2].executed, 1)


if __name__ == "__main__":
    unittest.main()

