#!/usr/bin/env python3
"""Source contracts for the opt-in Android-only native runtime adapter."""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
ADAPTER = (ROOT / "firmware/ios/AndariumRuntime.mm").read_text(encoding="utf-8")
HEADER = (ROOT / "firmware/ios/AndariumRuntime.h").read_text(encoding="utf-8")
HOST = (ROOT / "firmware/ios/GuestRuntimeBackend.h").read_text(encoding="utf-8")
DEVICE_HOST = (ROOT / "tests/firmware-andarium-device-host.mm").read_text(encoding="utf-8")


class EmbeddedAndariumRuntimeAdapterContractTests(unittest.TestCase):
    def test_route_only_selects_android_guest_and_disables_optional_engines(self) -> None:
        self.assertIn("KERNARIUM_RUNTIME_GUEST_ANDROID", ADAPTER)
        self.assertIn("KERNARIUM_RUNTIME_ENGINE_GADGETS", ADAPTER)
        self.assertIn("request.android_aot_disabled = 1", ADAPTER)
        self.assertNotIn("request.android_root = 1", ADAPTER)
        self.assertIn("KERNARIUM_RUNTIME_ANDROID_CAMERA_BLOCKED", ADAPTER)

    def test_host_allocations_cover_the_nested_xr_install_floor(self) -> None:
        self.assertIn("guestMemoryMiB = 4096", ADAPTER)
        self.assertIn("guestDataGiB = 32", ADAPTER)

    def test_refuses_simulator_missing_metal4_payload_and_entitlement(self) -> None:
        for condition in (
            "TARGET_OS_SIMULATOR",
            "MTLGPUFamilyMetal4",
            "release-manifest.json",
            "memory_entitlements().increased_memory_limit",
            "guest_memory_admitted(guestMemoryMiB)",
        ):
            self.assertIn(condition, ADAPTER)

    def test_never_claims_ios_or_launcher_evidence_from_android_engine_state(self) -> None:
        self.assertIn("stats.processor_count != 0", ADAPTER)
        self.assertIn("stats.presented_frames > self->_lastPresented", ADAPTER)
        self.assertIn("stats.display_active == 1", ADAPTER)
        self.assertNotIn("sys.boot_completed", ADAPTER)
        self.assertNotIn("SpringBoard", ADAPTER)
        self.assertIn("ONFMakeEmbeddedAndariumRuntimeForValidation", HEADER)
        self.assertIn("Android", HEADER)

    def test_lost_display_readiness_cancels_existing_contacts(self) -> None:
        self.assertIn("stats.display_active != 1", ADAPTER)
        self.assertIn("self->_ready = NO", ADAPTER)
        self.assertIn("[self cancelAllTouches]", ADAPTER)
        self.assertIn("KERNARIUM_RUNTIME_TOUCH_CONTACTS", ADAPTER)

    def test_stop_retries_runtime_sync_until_a_guest_result_is_reported(self) -> None:
        self.assertIn("KERNARIUM_RUNTIME_GUEST_STORAGE_NO_GUEST", ADAPTER)
        self.assertIn("KERNARIUM_RUNTIME_GUEST_STORAGE_NOT_REPORTED", ADAPTER)
        self.assertIn("kernarium_runtime_loader_request_stop()", ADAPTER)
        self.assertIn("AndariumRequiresReopen", ADAPTER)
        self.assertIn("status != 0", ADAPTER)

    def test_optional_view_preserves_legacy_display_path(self) -> None:
        self.assertIn("@optional", HOST)
        self.assertIn("nativeDisplayViewDidLayout", HOST)
        self.assertIn("isReady", HOST)

    def test_device_harness_requires_manual_start_and_does_not_claim_a_desktop(self) -> None:
        self.assertIn('setTitle:@"启动 Android"', DEVICE_HOST)
        self.assertIn("action:@selector(start)", DEVICE_HOST)
        self.assertIn("ONFMakeEmbeddedAndariumRuntimeForValidation", DEVICE_HOST)
        self.assertIn("Android 已开始执行。请查看实际画面并操作一次。", DEVICE_HOST)

    def test_device_harness_cancels_multitouch_and_quiesces_on_scene_change(self) -> None:
        self.assertIn("KERNARIUM_RUNTIME_TOUCH_CONTACTS", ADAPTER)
        self.assertIn("cancelTouches", DEVICE_HOST)
        self.assertIn("touchesMoved:", DEVICE_HOST)
        self.assertIn("touchesCancelled:", DEVICE_HOST)
        self.assertIn("sceneWillResignActive:", DEVICE_HOST)
        self.assertIn("sceneDidBecomeActive:", DEVICE_HOST)


if __name__ == "__main__":
    unittest.main()
