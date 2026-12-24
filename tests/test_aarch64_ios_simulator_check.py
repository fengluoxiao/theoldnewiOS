"""Reject receipts from the wrong execution mode, without launching a guest."""

import unittest

from scripts.firmware.aarch64_ios_simulator_check import validate_state


class SimulatorStateTests(unittest.TestCase):
    def setUp(self):
        self.state = {
            "phase": "completed", "result": "pass",
            "engine_returned": True, "engine_exit_status": 0,
            "engine_joined": True, "guest_executed": True,
            "guest_output": "ABCTD", "bridge_output": "ABCTD",
            "bridge_state": 4, "bridge_transitions": [2, 3, 4],
            "bridge_full_system": True, "bridge_exited": True,
            "touch_requests_queued": True, "guest_touch_verified": True,
            "bridge_exit_status": 0, "bridge_error": 0,
            "ios27_application_tested": True,
            "physical_device": False, "apple_firmware_executed": False,
        }

    def test_completed_full_system_guest(self):
        self.assertIs(validate_state(self.state), self.state)

    def test_old_elf_bridge_and_unobserved_lifecycle_are_not_full_system(self):
        for field in ("bridge_full_system", "bridge_transitions"):
            with self.subTest(missing=field), self.assertRaises(RuntimeError):
                validate_state({k: v for k, v in self.state.items() if k != field})
        for changes in (
            {"bridge_full_system": False},
            {"bridge_full_system": 1},
            {"bridge_transitions": [1, 2, 3, 4]},
            {"bridge_transitions": [3, 2, 4]},
            {"bridge_transitions": [2, 3, 5, 4]},
        ):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                validate_state(self.state | changes)

    def test_partial_output_late_crash_and_unjoined_engine_fail(self):
        for changes in (
            {"guest_output": ""},
            {"bridge_output": "AB!"},
            {"bridge_state": 5},
            {"bridge_exit_status": 7},
            {"bridge_exit_status": False},
            {"engine_exit_status": 1},
            {"engine_joined": False},
            {"touch_requests_queued": False},
            {"guest_touch_verified": False},
        ):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                validate_state(self.state | changes)
