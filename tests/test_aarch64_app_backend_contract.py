from __future__ import annotations

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
MAIN = (ROOT / "firmware/ios/main.m").read_text(encoding="utf-8")
BACKEND = (ROOT / "firmware/ios/ModernFirmwareBackend.inc").read_text(encoding="utf-8")
SKIN = (ROOT / "firmware/ios/DeviceSkin.inc").read_text(encoding="utf-8")
BUILDER = (ROOT / "scripts/firmware/build.py").read_text(encoding="utf-8")
UI = (ROOT / "firmware/engine/aarch64_qemu_ui.h").read_text(encoding="utf-8")
UI_SOURCE = (ROOT / "firmware/engine/aarch64_qemu_ui.c").read_text(encoding="utf-8")


class AArch64AppBackendContractTests(unittest.TestCase):
    def test_format_two_routes_to_distinct_aarch64_backend(self):
        self.assertIn('if ([manifest[@"format"] isEqual:@2])', MAIN)
        self.assertIn('ONFModernValidateManifest(root, manifest, error)', MAIN)
        self.assertIn('ONFModernQEMUArguments(folder, manifest, &error)', MAIN)
        self.assertIn('dlopen(path.fileSystemRepresentation, RTLD_NOW | RTLD_LOCAL)', BACKEND)
        self.assertIn('onios_aarch64_run', BACKEND)
        self.assertIn('qemu_ios_main', BACKEND)

    def test_jit_readiness_is_not_inferred_from_app_launch(self):
        self.assertIn('initWithJITReady:NO', MAIN)
        self.assertIn('ready = YES;', BACKEND)
        self.assertIn('#if TARGET_OS_SIMULATOR', BACKEND)
        self.assertIn('if (!ready)', BACKEND)
        self.assertIn('onios_aarch64_host_set_jit_ready', BACKEND)
        self.assertNotIn('TARGET_OS_SIMULATOR\n#endif\n    if (!ready)', BACKEND)

    def test_qemu_storage_input_and_display_arguments_are_real_devices(self):
        for argument in (
            'virtio-blk-pci,drive=esp',
            'virtio-blk-device,drive=os',
            'virtio-blk-device,drive=systemos',
            'virtio-tablet-device',
            'virtio-multitouch-device',
            'virtio-keyboard-device',
            'name=opt/org.unixnu/ramfb-size,string=',
        ):
            self.assertIn(argument, BACKEND)
        self.assertIn('file=fat:', BACKEND)
        self.assertIn('@\"-display\", @\"none\"', BACKEND)

    def test_frame_and_multitouch_are_connected_to_host_view(self):
        self.assertIn('qemu_ios_ui_display_info', BACKEND)
        self.assertIn('qemu_ios_ui_copy_frame', BACKEND)
        self.assertIn('qemu_ios_ui_touch', BACKEND)
        self.assertIn('ONIOS_AARCH64_TOUCH_SLOTS', BACKEND)
        self.assertIn('frameStride == frameWidth * 4', MAIN)
        self.assertIn('[self.modernBackend copyFrameInto:', MAIN)
        self.assertIn('self.modernBackend touchSlot:', MAIN)

    def test_device_controls_and_runstate_exports_are_integrated(self):
        self.assertIn('qemu_ios_ui_home', BACKEND)
        self.assertIn('qemu_ios_ui_pause', BACKEND)
        self.assertIn('qemu_ios_ui_resume', BACKEND)
        self.assertIn('qemu_ios_ui_shutdown', BACKEND)
        self.assertIn('qemu_ios_ui_pause', BACKEND)
        self.assertIn('qemu_ios_ui_resume', BACKEND)
        self.assertIn('self.modernBackend shutdown', MAIN)
        self.assertIn('buttonHandler', SKIN)

    def test_optional_dylib_embedding_and_proof_boundary_are_explicit(self):
        self.assertIn('OLDNEW_AARCH64_DYLIB', BUILDER)
        self.assertIn('Frameworks/libAArch64System.dylib', BUILDER)
        self.assertIn('guest_execution_proven', BUILDER)
        self.assertIn('ios_boot_proven', BUILDER)
        self.assertIn('false', BUILDER)


if __name__ == "__main__":
    unittest.main()
