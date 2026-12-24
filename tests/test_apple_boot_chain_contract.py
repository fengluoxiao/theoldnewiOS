from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.firmware.apple_boot_chain_contract import (
    APPLE_ROOT_AUTHORIZATION,
    REQUIRED_ROLES,
    BootChainError,
    audit,
)


PROFILE = {"product": "iPad7,1", "version": "17.7.11", "build": "21H461", "board": "j120ap"}


def make_fixture(root: Path) -> dict:
    files = {}
    digests = {}
    for role in sorted(REQUIRED_ROLES):
        relative = f"components/{role}.bin"
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = (role.encode("ascii") + b"\0") * 4
        path.write_bytes(payload)
        files[role] = relative
        digests[role] = hashlib.sha256(payload).hexdigest()
    manifest = {
        "schema": 1,
        "backend": "apple-boot-chain-ipados17",
        "profile": dict(PROFILE),
        "security": {
            "secureBoot": True,
            "appleSignatureVerification": True,
            "amfi": True,
            "allowTextFixups": False,
            "rootAuthorization": APPLE_ROOT_AUTHORIZATION,
            "textFixups": [],
        },
        "provenance": {
            "source": "apple-ipsw",
            "rootAuthorization": APPLE_ROOT_AUTHORIZATION,
            "externalVerifier": {
                "name": "authorized Apple-root verifier",
                "status": "apple-root-verified",
                "receiptSha256": digests["appleRootReceipt"],
            },
        },
        "files": files,
        "sha256": digests,
    }
    (root / "apple-boot-input.json").write_text(json.dumps(manifest), encoding="utf-8")
    return manifest


class AppleBootChainContractTests(unittest.TestCase):
    def test_complete_input_is_structural_only_and_launch_remains_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            make_fixture(Path(directory))
            report = audit(Path(directory))
            self.assertTrue(report["staticReady"])
            self.assertFalse(report["appleBootAuthorizationVerified"])
            self.assertFalse(report["guestBootVerified"])
            self.assertFalse(report["launchAllowed"])

    def test_fixture_passes_when_all_roles_and_receipt_are_bound(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_fixture(root)
            report = audit(root)
            self.assertTrue(report["staticReady"])
            self.assertTrue(report["externalAppleRootVerificationReceiptClaimPresent"])
            self.assertFalse(report["launchAllowed"])
            self.assertEqual(set(report["files"]), REQUIRED_ROLES)

    def test_missing_darwinboot_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = make_fixture(root)
            del manifest["files"]["darwinBoot"]
            del manifest["sha256"]["darwinBoot"]
            (root / "apple-boot-input.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(BootChainError, "exactly the Apple boot-chain roles"):
                audit(root)

    def test_owner_root_and_self_authored_receipt_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = make_fixture(root)
            manifest["security"]["ownerRootPolicy"] = True
            (root / "apple-boot-input.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(BootChainError, "owner root policy"):
                audit(root)

            manifest["security"].pop("ownerRootPolicy")
            manifest["provenance"]["externalVerifier"]["status"] = "self-authored"
            (root / "apple-boot-input.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(BootChainError, "external Apple-root verification"):
                audit(root)

    def test_digest_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = make_fixture(root)
            manifest["sha256"]["data"] = "b" * 64
            (root / "apple-boot-input.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(BootChainError, "sha256 mismatch for data"):
                audit(root)

    def test_receipt_digest_must_bind_receipt_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = make_fixture(root)
            manifest["provenance"]["externalVerifier"]["receiptSha256"] = "b" * 64
            (root / "apple-boot-input.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(BootChainError, "does not match appleRootReceipt bytes"):
                audit(root)


if __name__ == "__main__":
    unittest.main()
