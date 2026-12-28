#!/usr/bin/env python3
"""Checks the product builder admits only a pinned iPhoneOS Linux runtime."""

import importlib.util
import hashlib
import json
import os
from pathlib import Path
import plistlib
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "oldnew_firmware_build_contract", ROOT / "scripts/firmware/build.py"
)
BUILD = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BUILD)
FRAMEWORK_SPEC = importlib.util.spec_from_file_location(
    "oldnew_kernarium_ios_framework_builder_contract",
    ROOT / "scripts/firmware/kernarium_ios_framework_build.py",
)
FRAMEWORK_BUILDER = importlib.util.module_from_spec(FRAMEWORK_SPEC)
FRAMEWORK_SPEC.loader.exec_module(FRAMEWORK_BUILDER)


class KernariumLinuxBuildContractTests(unittest.TestCase):
    def test_kernarium_patch_digest_stays_in_sync_with_framework_builder(self) -> None:
        self.assertEqual(
            BUILD.KERNARIUM_IMAGE_BOOT_PATCH_SHA256,
            FRAMEWORK_BUILDER.PATCH_SHA256,
        )

    def test_qemu_meson_uses_the_configure_owned_virtualenv(self) -> None:
        text = (ROOT / "scripts/firmware/build.py").read_text(encoding="utf-8")
        self.assertIn("qemu_meson = build / 'pyvenv/bin/meson'", text)
        self.assertIn(
            "meson_args = [qemu_meson, 'configure', build, '-Doptimization=3']",
            text,
        )
        self.assertIn(
            "run([qemu_meson, 'introspect', '--buildoptions', build]",
            text,
        )
        self.assertNotIn("meson_args = ['meson'", text)

    def test_kernarium_objcxx_uses_cxx20_and_cxx_driver(self) -> None:
        text = (ROOT / "scripts/firmware/build.py").read_text(encoding="utf-8")
        self.assertIn(
            "run([cxx, *flags, '-std=gnu++20', *class_flags, *kernarium_include_flags, '-fobjc-arc', '-fmodules',",
            text,
        )
        self.assertIn(
            "host_linker = cxx if kernarium_link_objects else cc",
            text,
        )
        self.assertIn(
            "run([host_linker, *flags, host_object, *kernarium_link_objects, *zip_objects, preparer_lib, '-L', build, '-lOldFirmware',",
            text,
        )
        self.assertIn(
            "'-framework', 'UIKit', '-framework', 'Foundation', '-framework', 'CoreGraphics', '-framework', 'QuartzCore',",
            text,
        )

    def test_disabled_route_rejects_injected_framework_paths(self) -> None:
        with mock.patch.dict(os.environ, {"OLDNEW_KERNARIUM_SOURCE": "unexpected"}, clear=False):
            with self.assertRaisesRegex(RuntimeError, "Do not inject"):
                BUILD.validate_kernarium_linux_backend(False)

    def test_enabled_route_requires_framework_built_from_current_pin(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "kernarium"
            slice_root = root / ".build/package/ios-arm64"
            framework = slice_root / "KRuntime_6_18_4K.framework"
            framework.mkdir(parents=True)
            (root / "GuestHost/Sources").mkdir(parents=True)
            (root / "Kernarium/Runtime").mkdir(parents=True)
            for path in (
                root / "GuestHost/Sources/KernariumRuntimeLoader.h",
                root / "GuestHost/Sources/KernariumRuntimeLoader.mm",
                root / "Kernarium/Runtime/KernariumRuntime.h",
            ):
                path.write_bytes(b"fixture")
            (root / "Kernarium/Runtime/KernariumRuntime.h").write_text(
                "#define KERNARIUM_RUNTIME_API_VERSION 65U\n", encoding="utf-8")
            framework_binaries = {}
            for name in BUILD.KERNARIUM_FRAMEWORK_NAMES:
                directory_path = slice_root / (name + ".framework")
                directory_path.mkdir(parents=True, exist_ok=True)
                binary_path = directory_path / name
                binary_path.write_bytes((name + "-binary").encode())
                (directory_path / "Info.plist").write_bytes(plistlib.dumps({
                    "CFBundleExecutable": name,
                    "CFBundleIdentifier": BUILD.KERNARIUM_FRAMEWORK_IDENTIFIERS[name],
                }))
                framework_binaries[name] = {
                    "framework": name + ".framework",
                    "binary_sha256": hashlib.sha256(binary_path.read_bytes()).hexdigest(),
                }
            framework_receipt = root / ".build/framework-receipt.json"
            framework_receipt.parent.mkdir(parents=True, exist_ok=True)
            framework_receipt.write_text(json.dumps({
                "complete": True,
                "source": {
                    "commit": BUILD.LOCK["ios_userspace"]["kernarium"]["commit"],
                    "patch": {"sha256": BUILD.KERNARIUM_IMAGE_BOOT_PATCH_SHA256},
                },
                "android_guest_built": False,
                "android_runtime_packaged": False,
                "guest_execution_proven": False,
                "ios_userspace_boot_proven": False,
                "checks": {
                    name: {"passed": True} for name in (
                        "runtime_api_version", "privacy_manifests", "fexcore_absent",
                        "x86_engine_absent", "aot_diagnostics_absent",
                    )
                },
                "framework_binaries": framework_binaries,
            }), encoding="utf-8")
            package = root / ".build/compact-package"
            package.mkdir()
            (package / "firmware.json").write_text("{}\n", encoding="utf-8")
            (package / "receipt.json").write_text("{}\n", encoding="utf-8")
            fake_receipt = {
                "delivery": {"ipa_embed_limit_bytes": BUILD.KERNARIUM_PACKAGE_LIMIT_BYTES},
                "guest_execution_proven": False,
                "ios_userspace_boot_proven": False,
                "signature_policy": "skipped-idroid-parity",
            }
            fake_package_builder = SimpleNamespace(verify_compact_package_directory=lambda _: {
                "receipt": fake_receipt,
                "package_budget": {
                    "total_bytes": 8,
                    "file_records": [{"path": "firmware.json"}, {"path": "receipt.json"}],
                },
            })
            fake_spec = SimpleNamespace(loader=SimpleNamespace(exec_module=lambda _: None))

            fake_outputs = iter((
                BUILD.LOCK["ios_userspace"]["kernarium"]["commit"] + "\n",
                "",
                "arm64\n",
                "cmd LC_BUILD_VERSION\n platform IOS\n minos 27.0\n"
                "@rpath/MesaEGL.framework/MesaEGL\n"
                "@rpath/MesaGallium.framework/MesaGallium\n"
                "@rpath/KosmicKrisp.framework/KosmicKrisp\n",
                "_kernarium_runtime_get_api_v28\n_kernarium_runtime_image_boot_only\n",
            ))
            with mock.patch.object(BUILD, "run", side_effect=lambda *args, **kwargs: next(fake_outputs)):
                with mock.patch.object(BUILD.importlib.util, "spec_from_file_location", return_value=fake_spec), \
                        mock.patch.object(BUILD.importlib.util, "module_from_spec", return_value=fake_package_builder), \
                        mock.patch.dict(os.environ, {
                            "OLDNEW_KERNARIUM_SOURCE": str(root),
                            "OLDNEW_KERNARIUM_LINUX_FRAMEWORK": str(framework),
                            "OLDNEW_KERNARIUM_LINUX_FRAMEWORK_RECEIPT": str(framework_receipt),
                            "OLDNEW_KERNARIUM_LINUX_PACKAGE": str(package),
                        }, clear=False):
                    receipt = BUILD.validate_kernarium_linux_backend(True)

            self.assertEqual(receipt["guest_flavor"], "KERNARIUM_RUNTIME_GUEST_LINUX")
            self.assertEqual(set(receipt["framework_binaries"]), set(BUILD.KERNARIUM_FRAMEWORK_NAMES))
            self.assertEqual(receipt["package_bytes"], 8)
            self.assertFalse(receipt["guest_execution_proven"])
            self.assertFalse(receipt["ios_userspace_boot_proven"])
            self.assertFalse(receipt["guest_signature_verification"])
            self.assertFalse(receipt["apple_boot_authorization_required"])
            self.assertEqual(receipt["signature_policy"], "skipped-idroid-parity")

    def test_route_rejects_a_lock_file_that_requires_guest_verification(self) -> None:
        with mock.patch.dict(BUILD.LOCK["ios_userspace"]["guest"], {
            "guest_signature_verification": True,
        }, clear=False):
            with self.assertRaisesRegex(RuntimeError, "metadata-only signature policy"):
                BUILD.validate_kernarium_signature_policy()

    def test_android_framework_is_not_accepted_as_linux_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "kernarium"
            build_root = root / ".build"
            framework = build_root / "package/ios-arm64/KRuntime_Android_6_18_4K.framework"
            framework.mkdir(parents=True)
            package = build_root / "compact-package"
            package.mkdir()
            framework_receipt = build_root / "receipt.json"
            framework_receipt.write_text("{}\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {
                "OLDNEW_KERNARIUM_SOURCE": str(root),
                "OLDNEW_KERNARIUM_LINUX_FRAMEWORK": str(framework),
                "OLDNEW_KERNARIUM_LINUX_FRAMEWORK_RECEIPT": str(framework_receipt),
                "OLDNEW_KERNARIUM_LINUX_PACKAGE": str(package),
            }, clear=False):
                with mock.patch.object(BUILD, "run", side_effect=(
                    BUILD.LOCK["ios_userspace"]["kernarium"]["commit"] + "\n", "",
                )):
                    with self.assertRaisesRegex(RuntimeError, "KRuntime_6_18_4K"):
                        BUILD.validate_kernarium_linux_backend(True)


if __name__ == "__main__":
    unittest.main()
