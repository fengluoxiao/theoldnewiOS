from __future__ import annotations

import hashlib
import json
import os
import plistlib
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(ROOT / "scripts/firmware"), *sys.path]):
    import andarium_embed as andarium
    from andarium_macho import LC_BUILD_VERSION, LC_ID_DYLIB, LC_RPATH


def command(load_command: int, name: str) -> bytes:
    minimum = 12 if load_command == LC_RPATH else 24
    raw = name.encode("ascii") + b"\0"
    size = (minimum + len(raw) + 7) & ~7
    header = struct.pack("<II", load_command, size)
    fields = struct.pack("<I", minimum)
    if minimum == 24:
        fields += bytes(12)
    return header + fields + raw + bytes(size - minimum - len(raw))


def macho(name: str, loads: tuple[str, ...] = (), sdk: int = 27, platform: int = 2) -> bytes:
    cmds = [struct.pack("<6I", LC_BUILD_VERSION, 24, platform, 16 << 16, sdk << 16, 0),
            command(LC_ID_DYLIB, f"@rpath/{name}.framework/{name}")]
    cmds.extend(command(0xC, item) for item in loads)
    cmds.append(command(LC_RPATH, "@loader_path/.."))
    body = b"".join(cmds)
    header = struct.pack("<8I", 0xFEEDFACF, 0x0100000C, 0, 6,
                         len(cmds), len(body), 0, 0)
    return header + body


def write_bundle(root: Path, name: str, loads: tuple[str, ...] = (), sdk: int = 27) -> None:
    outer = root / f"{name}.xcframework"
    framework = outer / "ios-arm64" / f"{name}.framework"
    framework.mkdir(parents=True)
    (outer / "Info.plist").write_bytes(plistlib.dumps({
        "AvailableLibraries": [{"LibraryIdentifier": "ios-arm64",
                                "LibraryPath": f"{name}.framework",
                                "SupportedArchitectures": ["arm64"],
                                "SupportedPlatform": "ios"}],
        "CFBundlePackageType": "XFWK",
    }))
    (framework / name).write_bytes(macho(name, loads, sdk))
    (framework / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleExecutable": name,
        "CFBundlePackageType": "FMWK",
    }))
    (framework / "PrivacyInfo.xcprivacy").write_bytes(plistlib.dumps({"NSPrivacyTracking": False}))


class AndariumPreflightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.frameworks = self.root / "xcframeworks"
        self.system = self.root / "system"
        self.notices = self.root / "notices"
        self.frameworks.mkdir()
        self.system.mkdir()
        self.notices.mkdir()
        for name, loads in (
            ("KRuntime_Android_6_18_4K", (
                "@rpath/MesaEGL.framework/MesaEGL",
                "@rpath/KosmicKrisp.framework/KosmicKrisp",
            )),
            ("MesaEGL", ("@rpath/MesaGallium.framework/MesaGallium",)),
            ("MesaGallium", ()),
            ("KosmicKrisp", ()),
        ):
            write_bundle(self.frameworks, name, loads)
        (self.system / "boot").mkdir()
        (self.system / "guest").mkdir()
        (self.system / "boot/kernel-command-line.txt").write_text(
            "console=ttyS0 androidboot.hardware=kernarium\n", encoding="utf-8")
        (self.system / "guest/system.img").write_bytes(b"synthetic read-only disk fixture\n")
        disk_hash = hashlib.sha256((self.system / "guest/system.img").read_bytes()).hexdigest()
        (self.system / "guest/partition-layout.json").write_text(json.dumps({
            "schema_version": 2,
            "sector_size": 512,
            "system_disk": {"size_bytes": (self.system / "guest/system.img").stat().st_size,
                            "sha256": disk_hash},
        }), encoding="utf-8")
        inventory = []
        for path, role, fmt in (
            ("boot/kernel-command-line.txt", "kernel-command-line", "utf8-text"),
            ("guest/partition-layout.json", "partition-layout", "json"),
            ("guest/system.img", "system-disk", "raw-gpt-read-only"),
        ):
            inventory.append({"path": path, "role": role, "format": fmt,
                              "size": (self.system / path).stat().st_size})
        (self.system / "root").mkdir()
        accessory = "root/optional-arm64-ramdisk.img"
        (self.system / accessory).write_bytes(b"not part of the stock boot")
        root_record = {"boot_image": {"path": accessory}}
        self.enterContext(patch.object(andarium, "ANDROID_ROOT_RECORD_SHA256", hashlib.sha256(
            json.dumps(root_record, sort_keys=True, separators=(",", ":")).encode("ascii"),
        ).hexdigest()))
        (self.system / "release-manifest.json").write_text(json.dumps({
            "schema_version": 8,
            "acceptance": "accepted",
            "release_id": andarium.ANDROID_RELEASE,
            "product_family": andarium.ANDROID_FAMILY,
            "android": {"major": 17, "build_variant": "user"},
            "kernel": {"page_size": 4096, "release": "6.18.67-gc7cdb70f3102",
                       "final_tree": andarium.KERNEL_TREE, "abi_version": 30,
                       "abi_fingerprint": "0xaa85df28ff16d6b5"},
            "inventory": inventory,
            "root": root_record,
        }), encoding="utf-8")
        for name in andarium.NOTICE_FILES:
            (self.notices / name).write_text("Synthetic corresponding source notice.\n", encoding="utf-8")
        self.expected = self.root / "expected.json"
        self.refresh_expected()

    def input_files(self) -> dict[str, Path]:
        values: dict[str, Path] = {}
        names = andarium.BASE_FRAMEWORKS
        aot_outer = self.frameworks / f"{andarium.AOT}.xcframework"
        if aot_outer.exists():
            names += (andarium.AOT,)
        for name in names:
            framework = self.frameworks / f"{name}.xcframework" / "ios-arm64" / f"{name}.framework"
            for leaf in (name, "Info.plist", "PrivacyInfo.xcprivacy"):
                values[f"Frameworks/{name}.framework/{leaf}"] = framework / leaf
        for name in andarium.SYSTEM_FILES:
            values[f"{andarium.SYSTEM}/{name}"] = self.system / name
        for name in andarium.NOTICE_FILES:
            values[f"{andarium.NOTICES}/{name}"] = self.notices / name
        return values

    def refresh_expected(self) -> None:
        document = {"schema": 1, "source_commit": andarium.SOURCE_COMMIT,
                    "android_release": andarium.ANDROID_RELEASE,
                    "files": {name: hashlib.sha256(path.read_bytes()).hexdigest()
                              for name, path in self.input_files().items()}}
        self.expected.write_text(json.dumps(document), encoding="utf-8")

    def check(self) -> dict:
        return andarium.verify_and_stage(self.frameworks, self.system, self.notices, self.expected)

    def test_valid_accepted_manifest_preflights_using_actual_upstream_inventory_shape(self) -> None:
        result = self.check()
        self.assertEqual("preflight-only", result["state"])
        self.assertFalse(result["ios_boot_verified"])
        self.assertFalse(result["device_signature_verified"])
        self.assertEqual(andarium.ANDROID_RELEASE, result["android_release"])

    def test_manifest_file_hash_mismatch_is_refused(self) -> None:
        path = self.frameworks / "MesaEGL.xcframework/ios-arm64/MesaEGL.framework/MesaEGL"
        path.write_bytes(path.read_bytes() + b"tampered")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.check()

    def test_undeclared_framework_dependency_is_refused(self) -> None:
        path = self.frameworks / "MesaGallium.xcframework/ios-arm64/MesaGallium.framework/MesaGallium"
        path.write_bytes(macho("MesaGallium", ("@rpath/Missing.framework/Missing",)))
        self.refresh_expected()
        with self.assertRaisesRegex(ValueError, "unbound framework dependency"):
            self.check()

    def test_aot_framework_is_optional_but_included_when_runtime_links_it(self) -> None:
        runtime = self.frameworks / (
            "KRuntime_Android_6_18_4K.xcframework/ios-arm64/"
            "KRuntime_Android_6_18_4K.framework/KRuntime_Android_6_18_4K")
        runtime.write_bytes(macho("KRuntime_Android_6_18_4K", (
            "@rpath/MesaEGL.framework/MesaEGL",
            "@rpath/KosmicKrisp.framework/KosmicKrisp",
            f"@rpath/{andarium.AOT}.framework/{andarium.AOT}",
        )))
        write_bundle(self.frameworks, andarium.AOT)
        self.refresh_expected()
        result = self.check()
        self.assertIn(andarium.AOT, result["frameworks"])

    def test_aot_load_cannot_be_approved_without_framework(self) -> None:
        name = andarium.RUNTIME
        runtime = self.frameworks / f"{name}.xcframework/ios-arm64/{name}.framework/{name}"
        runtime.write_bytes(macho(name, (f"@rpath/{andarium.AOT}.framework/{andarium.AOT}",)))
        self.refresh_expected()
        with self.assertRaisesRegex(ValueError, "AOT file set does not match"):
            self.check()

    def test_simulator_slice_cannot_be_used_as_device_slice(self) -> None:
        outer = self.frameworks / "MesaEGL.xcframework/Info.plist"
        info = plistlib.loads(outer.read_bytes())
        info["AvailableLibraries"][0] = {**info["AvailableLibraries"][0],
                                         "SupportedPlatformVariant": "simulator"}
        outer.write_bytes(plistlib.dumps(info))
        with self.assertRaisesRegex(ValueError, "iPhoneOS device slice"):
            self.check()

    def test_simulator_mach_o_relabelled_in_plist_still_fails(self) -> None:
        path = self.frameworks / "KosmicKrisp.xcframework/ios-arm64/KosmicKrisp.framework/KosmicKrisp"
        path.write_bytes(macho("KosmicKrisp", platform=7))
        self.refresh_expected()
        with self.assertRaisesRegex(ValueError, "iPhoneOS SDK 27 device dylib"):
            self.check()

    def test_stage_does_not_publish_when_native_xcode_gate_fails(self) -> None:
        destination = self.root / "unsigned-payload"
        with patch.object(andarium, "xcode_27", side_effect=ValueError("test Xcode refusal")):
            with self.assertRaisesRegex(ValueError, "test Xcode refusal"):
                andarium.verify_and_stage(self.frameworks, self.system, self.notices,
                                          self.expected, destination)
        self.assertFalse(destination.exists())
        self.assertEqual(["expected.json", "notices", "system", "xcframeworks"],
                         sorted(path.name for path in self.root.iterdir()))

    def test_tampered_accessory_metadata_is_refused(self) -> None:
        manifest_path = self.system / "release-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["root"] = {"kind": "test"}
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        self.refresh_expected()
        with self.assertRaisesRegex(ValueError, "accepted r39 accessory record"):
            self.check()

    def test_unsigned_stage_keeps_original_manifest_and_excludes_boot_accessory(self) -> None:
        destination = self.root / "unsigned-payload"
        with patch.object(andarium, "xcode_27", return_value={"xcode": "fixture", "iphoneos_sdk": "27"}):
            report = andarium.verify_and_stage(self.frameworks, self.system, self.notices,
                                               self.expected, destination)
        self.assertEqual("unsigned-staging-only", report["state"])
        self.assertEqual(set(self.input_files()) | {andarium.RECEIPT}, {
            path.relative_to(destination).as_posix() for path in destination.rglob("*") if path.is_file()
        })
        self.assertEqual((self.system / "release-manifest.json").read_bytes(),
                         (destination / andarium.SYSTEM / "release-manifest.json").read_bytes())
        self.assertFalse(report["root_payload_embedded"])
        self.assertFalse(report["android_boot_verified"])

    def test_bad_image_binding_in_stage_leaves_no_output_even_after_copy(self) -> None:
        layout_path = self.system / "guest/partition-layout.json"
        layout = json.loads(layout_path.read_text(encoding="utf-8"))
        layout["system_disk"]["sha256"] = "0" * 64
        # Preserve its byte size so the verification reaches disk identity.
        layout_path.write_text(json.dumps(layout), encoding="utf-8")
        self.refresh_expected()
        destination = self.root / "unsigned-payload"
        with patch.object(andarium, "xcode_27", return_value={"xcode": "fixture", "iphoneos_sdk": "27"}):
            with self.assertRaisesRegex(ValueError, "partition layout does not bind"):
                andarium.verify_and_stage(self.frameworks, self.system, self.notices,
                                          self.expected, destination)
        self.assertFalse(destination.exists())
        self.assertFalse(list(self.root.glob("andarium-stage-*")))

    def test_hard_linked_framework_input_is_refused(self) -> None:
        binary = self.frameworks / "MesaEGL.xcframework/ios-arm64/MesaEGL.framework/MesaEGL"
        alias = self.root / "hardlink"
        try:
            os.link(binary, alias)
        except OSError as error:
            self.skipTest(f"filesystem does not permit creating hard links: {error}")
        with self.assertRaisesRegex(ValueError, "hard-linked input file"):
            self.check()


if __name__ == "__main__":
    unittest.main()
