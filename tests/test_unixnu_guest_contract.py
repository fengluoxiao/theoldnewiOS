from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts.firmware.unixnu_guest_contract import ContractError, audit


BACKEND_SOURCE = Path(__file__).resolve().parents[1] / "firmware/ios/ModernFirmwareBackend.inc"


PROFILE = {
    "id": "ipados-17.7.11-21H461",
    "product": "iPad7,1",
    "build": "21H461",
    "version": "17.7.11",
    "deviceClass": "j120ap",
}

ROLES = {
    "uefi": "uefi.fd",
    "variables": "variables.fd",
    "esp": "esp",
    "kernelcache": "kernelcache",
    "adt": "kernelcache.adt",
    "darwinBoot": "DarwinBoot.efi",
    "trustCache": "static.trustcache",
    "systemTrustCache": "system.trustcache",
    "rootPolicy": "root-policy.bundle",
    "data": "data.dbr",
    "os": "OS.dmg",
    "systemOS": "SystemOS.dmg",
}


def make_fixture(root: Path) -> dict:
    for key, relative in ROLES.items():
        path = root / relative
        if key == "esp":
            path = path / "EFI" / "BOOT"
            path.mkdir(parents=True)
            (path / "BOOTAA64.EFI").write_bytes(b"MZ" + b"efi")
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((key.encode("ascii") + b"\0") * 3)
    manifest = {
        "schema": 1,
        "backend": "unixnu-qemu-17.7.11",
        "profile": dict(PROFILE),
        "machine": "iPad7,1",
        "board": "j120ap",
        "qemuMachine": "virt",
        "cpu": "cortex-a710",
        "security": {
            "secureBoot": True,
            "appleSignatureVerification": True,
            "amfi": True,
            "allowTextFixups": False,
            "rootAuthorization": "Apple BootROM/iBoot and Apple-signed boot manifest",
            "textFixups": [],
        },
        "files": dict(ROLES),
    }
    (root / "unixnu-guest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


class UniXNUGuestContractTests(unittest.TestCase):
    def test_generic_format_two_is_not_allowed_to_claim_stock_ipados17(self):
        source = BACKEND_SOURCE.read_text(encoding="utf-8")
        self.assertIn("ONFModernIsStockIPadOS17", source)
        self.assertIn("iPadOS 17.7.11 不能使用通用 format-2 启动器", source)
        self.assertIn("DarwinBoot", source)

    def test_complete_bundle_is_static_ready_but_never_boot_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            make_fixture(Path(directory))
            report = audit(Path(directory))
            self.assertTrue(report["staticReady"])
            self.assertFalse(report["guestBootVerified"])
            self.assertFalse(report["appleBootAuthorizationVerified"])
            self.assertEqual(report["profile"]["build"], "21H461")
            self.assertIn("springboard-visible", report["evidenceRequired"])

    def test_all_typed_roles_are_required(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = make_fixture(root)
            del manifest["files"]["data"]
            (root / "unixnu-guest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ContractError, "exactly the typed boot-chain roles"):
                audit(root)

    def test_post_validation_text_fixups_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = make_fixture(root)
            manifest["security"]["textFixups"] = ["dyld_shared_cache_arm64.15,offset,old,new"]
            (root / "unixnu-guest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ContractError, "textFixups"):
                audit(root)

    def test_owner_root_is_rejected_as_an_apple_boot_authorization_chain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = make_fixture(root)
            manifest["security"]["rootAuthorization"] = "repository owner key"
            (root / "unixnu-guest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ContractError, "security.rootAuthorization"):
                audit(root)

    def test_profile_identity_is_bound_to_the_selected_build(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = make_fixture(root)
            manifest["profile"]["build"] = "24A446"
            (root / "unixnu-guest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ContractError, "profile.build"):
                audit(root)

    def test_upstream_profile_text_fixups_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_fixture(root)
            profile = root / "profile.toml"
            profile.write_text(
                '[ipsw]\nproduct = "iPad7,1"\nversion = "17.7.11"\nbuild = "21H461"\n'
                '[payload]\ntext_fixups = ["dyld_shared_cache_arm64.15,offset,old,new"]\n',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ContractError, "profile declares text_fixups"):
                audit(root, profile)

    def test_upstream_profile_without_fixups_can_pass_static_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_fixture(root)
            profile = root / "profile.toml"
            profile.write_text(
                '[ipsw]\nproduct = "iPad7,1"\nversion = "17.7.11"\nbuild = "21H461"\n'
                '[payload]\ntext_fixups = []\n',
                encoding="utf-8",
            )
            report = audit(root, profile)
            self.assertTrue(report["staticReady"])

    def test_declared_digest_is_checked(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = make_fixture(root)
            manifest["sha256"] = {"data": hashlib.sha256(b"wrong").hexdigest()}
            (root / "unixnu-guest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ContractError, "sha256 mismatch for data"):
                audit(root)

    def test_symlinked_parent_component_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = make_fixture(root)
            nested = root / "nested"
            manifest["files"]["data"] = "nested/data.bin"
            (root / "unixnu-guest.json").write_text(json.dumps(manifest), encoding="utf-8")

            path_type = type(root)
            original_is_symlink = path_type.is_symlink

            def is_symlink(candidate: Path) -> bool:
                return candidate.name == nested.name or original_is_symlink(candidate)

            with mock.patch.object(path_type, "is_symlink", is_symlink):
                with self.assertRaisesRegex(ContractError, "symlink is not allowed"):
                    audit(root)


if __name__ == "__main__":
    unittest.main()
