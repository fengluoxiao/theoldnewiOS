"""Evidence and scope guards for the iOS 27-only authored loader fixture."""

from pathlib import Path
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "tests/firmware-andarium-simulator-fixture.mm"
ADAPTER = ROOT / "firmware/ios/AndariumRuntime.mm"
PRODUCT_BUILDER = ROOT / "scripts/firmware/build.py"
SCRIPT = ROOT / "scripts/firmware/andarium_simulator_fixture.py"
WORKFLOW = ROOT / ".github/workflows/andarium-host-check.yml"

spec = importlib.util.spec_from_file_location("andarium_simulator_fixture", SCRIPT)
runner = importlib.util.module_from_spec(spec)
assert spec.loader is not None
sys.path.insert(0, str(SCRIPT.parent))
spec.loader.exec_module(runner)


def good_state() -> tuple[dict, list[dict]]:
    events = [
        "select", "run", "frame-1", "touch:0:8192:24575:1",
        "touch:0:16384:16384:1", "touch:0:24575:8192:0", "frame-2",
        "cancel:1", "sync", "stop", "run-return",
    ]
    screens = [
        {"sha256": "a" * 64, "pixel_oracle": {"passed": True}},
        {"sha256": "b" * 64, "pixel_oracle": {"passed": True}},
    ]
    state = {
        "schema": 1, "test": "authored-andarium-loader-ios27-simulator",
        "phase": "completed", "nonce": "fixture-nonce",
        "physical_device": False, "android_boot_verified": False,
        "apple_guest_boot_verified": False,
        "production_factory_refused_simulator": True,
        "cancelled_before_start": True, "overlap_rejected": True,
        "forced_stop_status": -81, "stop_callbacks": 1,
        "view_detached_after_stop": True, "restart_rejected_after_failure": True,
        "isolated_data_written": True, "bundle_sentinel_preserved": True,
        "states": [1, 3, 5], "events": events,
        "host_status_contract_passed": True,
        "battery": {
            "physical_device": False, "host_to_guest_sync_verified": False,
            "monitoring_enabled_restored": True, "level_percent": None, "charge_state": "unknown",
            "normalization_contract": {"passed": True, "level_cases": 6, "state_cases": 5},
        },
        "metal_readback": {
            "command_completed": True, "guest_vgpu_verified": False,
            "device": "Simulator fixture device", "words_expected": 64, "words_matched": 64,
        },
    }
    return state, screens


class AndariumSimulatorFixtureContract(unittest.TestCase):
    def test_product_contains_no_fixture_export_or_compile_flag(self):
        adapter = ADAPTER.read_text(encoding="utf-8")
        product = PRODUCT_BUILDER.read_text(encoding="utf-8")
        self.assertIn(
            "#if defined(ONF_ANDARIUM_SIMULATOR_FIXTURE) && !TARGET_OS_SIMULATOR",
            adapter,
        )
        self.assertIn("ONFMakeAndariumSimulatorFixture", adapter)
        self.assertIn("#if defined(ONF_ANDARIUM_SIMULATOR_FIXTURE)", adapter)
        self.assertNotIn("ONF_ANDARIUM_SIMULATOR_FIXTURE", product)
        self.assertNotIn("ONFMakeAndariumSimulatorFixture", product)

    def test_authored_loader_does_not_link_or_download_a_guest_runtime(self):
        source = SOURCE.read_text(encoding="utf-8")
        script = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("#if !TARGET_OS_SIMULATOR", source)
        self.assertIn("int kernarium_runtime_loader_run(MTKView *view", source)
        self.assertNotIn("kernarium_runtime_loader_select" + "(", PRODUCT_BUILDER.read_text(encoding="utf-8"))
        self.assertIn("upstream", script)
        self.assertIn("authored loader", script)

    def test_both_relative_header_paths_resolve_under_the_upstream_checkout(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "kernarium"
            loader_directory = root / "GuestHost/Sources"
            runtime_directory = root / "Kernarium/Runtime"
            loader_directory.mkdir(parents=True)
            runtime_directory.mkdir(parents=True)
            (loader_directory / "KernariumRuntimeLoader.h").write_text("loader\n", encoding="utf-8")
            (runtime_directory / "KernariumRuntime.h").write_text("runtime\n", encoding="utf-8")
            repository, headers = runner.header_sources(loader_directory)
            self.assertEqual(root.resolve(), repository)
            self.assertEqual(
                "loader\n",
                headers[Path("GuestHost/Sources/KernariumRuntimeLoader.h")].read_text(encoding="utf-8"),
            )
            self.assertEqual(
                "runtime\n",
                headers[Path("Kernarium/Runtime/KernariumRuntime.h")].read_text(encoding="utf-8"),
            )

    def test_receipt_requires_pixels_input_order_and_refusal_as_separate_facts(self):
        state, screens = good_state()
        runner.validate(state, "fixture-nonce", screens)

        bad = dict(state)
        bad["android_boot_verified"] = True
        with self.assertRaises(RuntimeError):
            runner.validate(bad, "fixture-nonce", screens)

        bad = dict(state)
        bad["events"] = ["select", "run", "frame-1", "stop", "touch:0:1:2:1", "run-return"]
        with self.assertRaises((RuntimeError, KeyError, IndexError)):
            runner.validate(bad, "fixture-nonce", screens)

        bad_screens = [dict(screens[0]), dict(screens[1])]
        bad_screens[1] = {"sha256": "b" * 64, "pixel_oracle": {"passed": False}}
        with self.assertRaises(RuntimeError):
            runner.validate(state, "fixture-nonce", bad_screens)

    def test_forced_stop_cannot_pass_as_a_clean_exit(self):
        state, screens = good_state()
        state["states"] = [1, 3, 4]
        with self.assertRaisesRegex(RuntimeError, "Unexpected main-adapter state sequence"):
            runner.validate(state, "fixture-nonce", screens)

    def test_battery_receipt_requires_valid_host_reading_and_refuses_guest_claims(self):
        for changes in ({"level_percent": 101}, {"level_percent": False},
                        {"monitoring_enabled_restored": False}, {"physical_device": True},
                        {"host_to_guest_sync_verified": True}, {"normalization_contract": {"passed": False}}):
            with self.subTest(changes=changes):
                state, screens = good_state()
                state["battery"].update(changes)
                with self.assertRaisesRegex(RuntimeError, "Invalid host battery evidence"):
                    runner.validate(state, "fixture-nonce", screens)

    def test_receipt_requires_host_status_classification(self):
        state, screens = good_state()
        state["host_status_contract_passed"] = False
        with self.assertRaisesRegex(RuntimeError, "Missing host status classification evidence"):
            runner.validate(state, "fixture-nonce", screens)

    def test_metal_receipt_requires_completed_exact_readback_not_guest_vgpu(self):
        for changes in ({"words_matched": 63}, {"command_completed": False},
                        {"device": ""}, {"guest_vgpu_verified": True}):
            with self.subTest(changes=changes):
                state, screens = good_state()
                state["metal_readback"].update(changes)
                with self.assertRaisesRegex(RuntimeError, "invalid Simulator Metal readback"):
                    runner.validate(state, "fixture-nonce", screens)

    def test_launcher_passes_nonce_in_child_environment_and_preserves_toolchain(self):
        with tempfile.TemporaryDirectory() as temporary:
            evidence = Path(temporary)
            original = {"DEVELOPER_DIR": "/Applications/Xcode-27.app/Contents/Developer"}
            with (patch.object(runner.graphics, "COMMAND_ENV", original),
                  patch.object(runner.graphics, "bounded_command",
                               return_value=(0, "fixture: 123\n", False, 14)) as command):
                self.assertEqual(runner.launch_fixture("fixture-udid", "run-nonce", evidence),
                                 "fixture: 123\n")
            command.assert_called_once_with(
                ["xcrun", "simctl", "launch", "--terminate-running-process",
                 "fixture-udid", runner.BUNDLE],
                timeout=90,
                env=dict(original, SIMCTL_CHILD_ONF_ANDARIUM_FIXTURE_NONCE="run-nonce"),
            )
            self.assertNotIn("SIMCTL_CHILD_ONF_ANDARIUM_FIXTURE_NONCE", original)
            self.assertIn(
                "fixture: 123\n",
                (evidence / "simctl-launch.log").read_text(encoding="utf-8"))

    def test_simulator_readiness_receives_owned_simulator_record(self):
        with tempfile.TemporaryDirectory() as temporary:
            evidence = Path(temporary)
            report = {}
            with patch.object(runner.graphics, "wait_until_responsive") as ready:
                runner.wait_responsive("owned-simulator", evidence, report)
            ready.assert_called_once_with(
                "owned-simulator", evidence,
                {"simulator": {"udid": "owned-simulator"}}, timeout=360,
            )

    def test_state_timeout_survives_diagnostic_failure_with_partial_frame_evidence(self):
        with tempfile.TemporaryDirectory() as temporary:
            evidence = Path(temporary)
            (evidence / "Documents").mkdir()
            udid = "ca56e822-02ce-4a2a-a593-6b01598dd663"
            frame = {"image": "first.png", "sha256": "a" * 64}

            def bounded(args, **kwargs):
                if args[2] == "create":
                    return 0, udid, False, len(udid)
                if args[2] == "get_app_container":
                    return 0, str(evidence), False, len(str(evidence))
                return 0, "", False, 0

            with (patch.object(runner.graphics, "bounded_command", side_effect=bounded),
                  patch.object(runner.graphics, "wait_until_responsive"),
                  patch.object(runner, "launch_fixture", return_value="fixture: 123"),
                  patch.object(runner, "wait_state", side_effect=[
                      {"phase": "first-frame"}, TimeoutError("touch-frame timed out"),
                  ]), patch.object(runner, "screenshot", return_value=frame),
                  patch.object(runner.graphics, "collect_simulator_failure_diagnostics",
                               side_effect=OSError("diagnostic output unavailable"))):
                with self.assertRaisesRegex(TimeoutError, "touch-frame timed out"):
                    runner.run(evidence / "Fixture.app", {"identifier": "runtime"},
                               {"identifier": "device", "name": "iPhone"},
                               evidence, evidence / "verifier", 90)

            failure = json.loads((evidence / "andarium-simulator-failure.json").read_text(encoding="utf-8"))
            self.assertEqual(failure["simulator"]["udid"], udid)
            self.assertEqual(failure["error"], "TimeoutError: touch-frame timed out")
            self.assertEqual(failure["simulator_log_error"], "diagnostic output unavailable")
            self.assertEqual(failure["screenshots"], [frame])

    def test_screenshot_accepts_fresh_png_after_simctl_timeout(self):
        with tempfile.TemporaryDirectory() as temporary:
            evidence = Path(temporary)
            image = evidence / "frame.png"
            verifier = evidence / "verifier"
            calls = []
            payload = b"fresh simulator png bytes" * 2

            def bounded(args, **kwargs):
                calls.append((list(map(str, args)), kwargs))
                Path(args[-1]).write_bytes(payload)
                return None, "hung on exit", True, 12

            with patch.object(runner.graphics, "bounded_command", side_effect=bounded), \
                    patch.object(runner.graphics, "command",
                                 return_value=(0, '{"passed": true}')):
                result = runner.screenshot(
                    "fixture-udid", (255, 0, 0), "frame", evidence, verifier)

            self.assertTrue(result["capture_timed_out"])
            self.assertEqual(result["capture_attempt"], 1)
            self.assertEqual(result["sha256"], runner.digest(image))
            self.assertEqual(result["pixel_oracle"], {"passed": True})
            self.assertEqual(calls[0][0][2:5], ["io", "fixture-udid", "screenshot"])
            self.assertEqual(calls[0][1]["timeout"], runner.SCREENSHOT_TIMEOUT_SECONDS)
            log = (evidence / "frame-simctl.log").read_text(encoding="utf-8")
            self.assertIn("timed_out=True", log)
            self.assertIn(f"wrote {len(payload)} bytes before timeout", log)

    def test_screenshot_retries_timeout_without_fresh_png(self):
        with tempfile.TemporaryDirectory() as temporary:
            evidence = Path(temporary)
            image = evidence / "frame.png"
            image.write_bytes(b"stale screenshot must not be reused")
            verifier = evidence / "verifier"
            calls = []

            def bounded(args, **kwargs):
                calls.append(list(map(str, args)))
                self.assertFalse(image.exists())
                return None, "", True, 0

            with patch.object(runner.graphics, "bounded_command", side_effect=bounded), \
                    patch.object(runner.time, "sleep"):
                with self.assertRaisesRegex(
                        RuntimeError, "after 5 attempts"):
                    runner.screenshot(
                        "fixture-udid", (0, 255, 0), "frame", evidence, verifier)

            self.assertEqual(len(calls), runner.SCREENSHOT_ATTEMPTS)
            log = (evidence / "frame-simctl.log").read_text(encoding="utf-8")
            self.assertEqual(log.count("timed_out=True"), runner.SCREENSHOT_ATTEMPTS)
            self.assertFalse(image.exists())

    def test_simctl_command_retries_timeout_using_bounded_output(self):
        with patch.object(runner.graphics, "bounded_command", side_effect=[
                (None, "first attempt", True, 13),
                (0, "second attempt\n", False, 15),
            ]) as command, patch.object(runner.time, "sleep"):
            code, output = runner.simctl_command(
                ["get_app_container", "fixture-udid", runner.BUNDLE, "data"],
                timeout=90, attempts=3)

        self.assertEqual((code, output), (0, "second attempt\n"))
        self.assertEqual(command.call_count, 2)
        self.assertEqual(command.call_args_list[0].args[0], [
            "xcrun", "simctl", "get_app_container",
            "fixture-udid", runner.BUNDLE, "data",
        ])
        self.assertEqual(command.call_args_list[0].kwargs["timeout"], 90)

    def test_wrong_or_malformed_nonce_receipt_is_ignored(self):
        with tempfile.TemporaryDirectory() as temporary:
            documents = Path(temporary)
            receipt = documents / runner.STATE_NAME
            for invalid in ('{"nonce":"different-run","phase":"completed"}', '[]', '{'):
                receipt.write_text(invalid, encoding="utf-8")
                self.assertEqual(runner.read_state(documents, "current-run"), {})
            receipt.write_text('{"nonce":"current-run","phase":"completed"}', encoding="utf-8")
            self.assertEqual(runner.read_state(documents, "current-run")["phase"], "completed")

    def test_documentation_and_action_select_ios27_simulator_only(self):
        workflow = WORKFLOW.read_text(encoding="utf-8")
        self.assertIn("runs-on: xcode-27", workflow)
        self.assertIn("--loader-source", workflow)
        self.assertIn("--evidence", workflow)
        self.assertNotRegex(workflow, r"(?m)\bruns-on:\s*ubuntu")
        self.assertNotIn("codesign", workflow)
        self.assertNotIn(".ipa", workflow.lower())
        self.assertIn("iOS 27 Simulator", workflow)

    def test_outputs_must_be_new_direct_children(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            destination = runner.new_directory(parent / "new", parent)
            self.assertTrue(destination.is_dir())
            with self.assertRaises(ValueError):
                runner.new_directory(destination, parent)


if __name__ == "__main__":
    unittest.main()
