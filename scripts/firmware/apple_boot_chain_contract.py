#!/usr/bin/env python3
"""Fail-closed admission contract for an Apple-rooted modern guest.

This module is deliberately only an input contract.  It does not decrypt an
IPSW, manufacture an Image4 ticket, replace a root policy, patch executable
pages, or claim that Apple authenticated anything.  The verifier that produces
the detached receipt is an external, platform-specific step.  Until that
receipt and every boot-chain role are present, a caller must not construct a
QEMU launch command.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


PROFILE = {
    "product": "iPad7,1",
    "version": "17.7.11",
    "build": "21H461",
    "board": "j120ap",
}

REQUIRED_ROLES = {
    "buildManifest",
    "bootManifest",
    "darwinBoot",
    "kernelcache",
    "adt",
    "staticTrustCache",
    "systemTrustCache",
    "rootPolicy",
    "data",
    "os",
    "systemOS",
    "appleRootReceipt",
}

APPLE_ROOT_AUTHORIZATION = "Apple BootROM/iBoot and Apple-signed boot manifest"


class BootChainError(ValueError):
    """The modern guest is missing an Apple-rooted boot input."""


def _json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BootChainError(f"cannot read JSON {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise BootChainError(f"JSON must be an object: {path}")
    return value


def _relative(value: Any, key: str) -> Path:
    if not isinstance(value, str) or not value or "\\" in value:
        raise BootChainError(f"files.{key} must be a relative POSIX path")
    path = Path(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise BootChainError(f"files.{key} escapes the selected boot input directory")
    return path


def _reject_links(root: Path, path: Path) -> None:
    try:
        relative = path.relative_to(root)
    except ValueError as exc:
        raise BootChainError(f"boot input escapes root: {path}") from exc
    current = root
    for part in relative.parts:
        current /= part
        if current.is_symlink():
            raise BootChainError(f"symlinks are not allowed in boot input: {current}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _check_identity(manifest: dict[str, Any]) -> None:
    if manifest.get("schema") != 1:
        raise BootChainError("schema must be integer 1")
    if manifest.get("backend") != "apple-boot-chain-ipados17":
        raise BootChainError("backend must be apple-boot-chain-ipados17")
    profile = manifest.get("profile")
    if not isinstance(profile, dict):
        raise BootChainError("profile is required")
    for key, expected in PROFILE.items():
        if profile.get(key) != expected:
            raise BootChainError(f"profile.{key} must equal {expected!r}")


def _check_security(manifest: dict[str, Any]) -> None:
    security = manifest.get("security")
    if not isinstance(security, dict):
        raise BootChainError("security is required")
    required = {
        "secureBoot": True,
        "appleSignatureVerification": True,
        "amfi": True,
        "allowTextFixups": False,
        "rootAuthorization": APPLE_ROOT_AUTHORIZATION,
    }
    for key, expected in required.items():
        actual = security.get(key)
        mismatch = actual is not expected if isinstance(expected, bool) else actual != expected
        if mismatch:
            raise BootChainError(f"security.{key} must be {expected!r}")
    fixups = security.get("textFixups", [])
    if not isinstance(fixups, list) or fixups:
        raise BootChainError("textFixups must be an empty list")
    if security.get("ownerRootPolicy") is True:
        raise BootChainError("repository owner root policy is not Apple boot authorization")


def audit(root: Path, manifest_path: Path | None = None) -> dict[str, Any]:
    root = Path(root).resolve()
    if not root.is_dir() or root.is_symlink():
        raise BootChainError(f"boot input root must be a real directory: {root}")
    path = (root / "apple-boot-input.json") if manifest_path is None else Path(manifest_path)
    path = path.resolve()
    _reject_links(root, path)
    manifest = _json(path)
    _check_identity(manifest)
    _check_security(manifest)
    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != REQUIRED_ROLES:
        actual = sorted(files) if isinstance(files, dict) else None
        raise BootChainError(
            "files must contain exactly the Apple boot-chain roles "
            f"{sorted(REQUIRED_ROLES)!r}; got {actual!r}")
    digests = manifest.get("sha256")
    if not isinstance(digests, dict) or set(digests) != REQUIRED_ROLES:
        raise BootChainError("sha256 must bind every Apple boot-chain role")
    checked: dict[str, dict[str, Any]] = {}
    for role in sorted(REQUIRED_ROLES):
        relative = _relative(files[role], role)
        component = root / relative
        _reject_links(root, component)
        if not component.is_file() or component.stat().st_size == 0:
            raise BootChainError(f"files.{role} must name a non-empty regular file")
        expected = digests[role]
        if not isinstance(expected, str) or len(expected) != 64 or \
                any(char not in "0123456789abcdefABCDEF" for char in expected):
            raise BootChainError(f"sha256.{role} must be a hexadecimal digest")
        actual = _sha256(component)
        if actual.lower() != expected.lower():
            raise BootChainError(f"sha256 mismatch for {role}")
        checked[role] = {"path": relative.as_posix(), "bytes": component.stat().st_size,
                         "sha256": actual}

    provenance = manifest.get("provenance")
    if not isinstance(provenance, dict) or provenance.get("source") != "apple-ipsw":
        raise BootChainError("provenance.source must be apple-ipsw")
    if provenance.get("rootAuthorization") != APPLE_ROOT_AUTHORIZATION:
        raise BootChainError("provenance must name the Apple BootROM/iBoot root")
    verifier = provenance.get("externalVerifier")
    if not isinstance(verifier, dict) or verifier.get("status") != "apple-root-verified":
        raise BootChainError(
            "an external Apple-root verification receipt is required; "
            "a download or a self-authored boolean is insufficient")
    receipt_sha = verifier.get("receiptSha256")
    if not isinstance(verifier.get("name"), str) or not verifier["name"] or \
            not isinstance(receipt_sha, str) or len(receipt_sha) != 64 or \
            any(char not in "0123456789abcdefABCDEF" for char in receipt_sha):
        raise BootChainError("externalVerifier must bind its verifier name and receipt digest")
    if checked["appleRootReceipt"]["sha256"].lower() != receipt_sha.lower():
        raise BootChainError("externalVerifier receipt digest does not match appleRootReceipt bytes")

    # This is still input admission.  It cannot establish that QEMU actually
    # authenticated the verifier's claim, handed DarwinBoot to XNU or reached
    # SpringBoard. In particular, staticReady is not permission to launch.
    return {
        "schema": 1,
        "profile": PROFILE,
        "staticReady": True,
        "guestBootVerified": False,
        "appleBootAuthorizationVerified": False,
        "externalAppleRootVerificationReceiptClaimPresent": True,
        "launchAllowed": False,
        "files": checked,
        "evidenceRequired": ["darwinboot-handoff", "xnu-launchd", "springboard-visible",
                             "guest-touch-roundtrip"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = audit(args.root, args.manifest)
    except BootChainError as exc:
        report = {"schema": 1, "staticReady": False, "launchAllowed": False,
                  "guestBootVerified": False, "appleBootAuthorizationVerified": False,
                  "error": str(exc)}
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 2
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
