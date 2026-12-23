#!/usr/bin/env python3
"""Audit a prepared UniXNU iPadOS 17.7.11 guest without launching it.

This tool deliberately stops at a structural/security contract.  It does not
decrypt an IPSW, acquire Apple authorization, alter executable pages, or claim
that a guest can boot.  A package passes this audit only when every role needed
by the documented UniXNU hand-off is present, bound to the exact profile, and
the manifest explicitly keeps Apple's signature checks enabled.  A real iOS 27
host run must still produce independent DarwinBoot, launchd, SpringBoard and
touch evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import tomllib
from pathlib import Path
from typing import Any


PROFILE = {
    "id": "ipados-17.7.11-21H461",
    "product": "iPad7,1",
    "build": "21H461",
    "version": "17.7.11",
    "deviceClass": "j120ap",
}

# These are roles consumed by the UniXNU/DarwinBoot hand-off.  The generic
# format-2 package intentionally has a smaller five-file contract; this list
# must not be silently reduced to make an import pass.
REQUIRED_FILES = {
    "uefi",
    "variables",
    "esp",
    "kernelcache",
    "adt",
    "darwinBoot",
    "trustCache",
    "systemTrustCache",
    "rootPolicy",
    "data",
    "os",
    "systemOS",
}

REQUIRED_SECURITY = {
    "secureBoot": True,
    "appleSignatureVerification": True,
    "amfi": True,
    "allowTextFixups": False,
    "rootAuthorization": "Apple BootROM/iBoot and Apple-signed boot manifest",
}


class ContractError(ValueError):
    """A prepared guest does not satisfy the static contract."""


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ContractError(f"cannot read JSON: {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ContractError(f"manifest must be a JSON object: {path}")
    return value


def _relative_path(value: Any, key: str) -> Path:
    if not isinstance(value, str) or not value or "\\" in value:
        raise ContractError(f"files.{key} must be a non-empty relative POSIX path")
    path = Path(value)
    if path.is_absolute() or ".." in path.parts or "." in path.parts:
        raise ContractError(f"files.{key} escapes the selected guest directory")
    if any(part in {"", ".", ".."} for part in path.parts):
        raise ContractError(f"files.{key} contains an invalid path component")
    return path


def _reject_links(path: Path, *, root: Path | None = None) -> None:
    if root is not None:
        try:
            relative = path.relative_to(root)
        except ValueError as exc:
            raise ContractError(f"guest input escapes the selected guest directory: {path}") from exc
        current = root
        for component in relative.parts:
            current = current / component
            if current.is_symlink():
                raise ContractError(f"symlink is not allowed in guest input: {current}")
    elif path.is_symlink():
        raise ContractError(f"symlink is not allowed in guest input: {path}")
    if path.is_dir():
        for child in path.iterdir():
            _reject_links(child, root=root)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _check_profile(manifest: dict[str, Any], profile_toml: Path | None = None) -> None:
    if manifest.get("schema") != 1:
        raise ContractError("schema must be integer 1")
    if manifest.get("backend") != "unixnu-qemu-17.7.11":
        raise ContractError("backend must be unixnu-qemu-17.7.11")
    profile = manifest.get("profile")
    if not isinstance(profile, dict):
        raise ContractError("profile must contain the selected IPSW identity")
    for key, expected in PROFILE.items():
        if profile.get(key) != expected:
            raise ContractError(f"profile.{key} must equal {expected!r}")
    if manifest.get("machine") != "iPad7,1":
        raise ContractError("machine must be iPad7,1")
    if manifest.get("board") != "j120ap":
        raise ContractError("board must be j120ap")
    if manifest.get("qemuMachine") != "virt":
        raise ContractError("qemuMachine must be explicitly declared as virt")
    if manifest.get("cpu") != "cortex-a710":
        raise ContractError("cpu must be explicitly declared as cortex-a710")
    if profile_toml is not None:
        try:
            profile = tomllib.loads(profile_toml.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
            raise ContractError(f"cannot read UniXNU profile TOML: {profile_toml}: {exc}") from exc
        ipsw = profile.get("ipsw")
        if not isinstance(ipsw, dict) or any(ipsw.get(key) != PROFILE[profile_key] for key, profile_key in (
            ("product", "product"), ("version", "version"), ("build", "build"))):
            raise ContractError("UniXNU profile TOML does not match iPad7,1 / 17.7.11 / 21H461")
        fixups = profile.get("payload", {}).get("text_fixups", [])
        if not isinstance(fixups, list) or fixups:
            raise ContractError(
                "the selected UniXNU profile declares text_fixups; remove the fixups and prove the guest still boots "
                "before claiming the Apple signature chain is preserved"
            )


def _check_security(manifest: dict[str, Any]) -> None:
    security = manifest.get("security")
    if not isinstance(security, dict):
        raise ContractError("security must explicitly retain the guest checks")
    for key, expected in REQUIRED_SECURITY.items():
        actual = security.get(key)
        mismatch = actual is not expected if isinstance(expected, bool) else actual != expected
        if mismatch:
            raise ContractError(f"security.{key} must be {expected!r}")
    fixups = security.get("textFixups", [])
    if not isinstance(fixups, list) or fixups:
        raise ContractError("textFixups must be an empty list; post-validation code rewriting is forbidden")
    if security.get("guestBootVerified", False) is True or manifest.get("guestBootVerified", False) is True:
        raise ContractError("guestBootVerified cannot be asserted by a static manifest")


def audit(root: Path, profile_toml: Path | None = None) -> dict[str, Any]:
    root = Path(root)
    if root.is_symlink():
        raise ContractError(f"guest root must be a real directory: {root}")
    root = root.resolve()
    if not root.is_dir():
        raise ContractError(f"guest root must be a real directory: {root}")
    manifest_path = root / "unixnu-guest.json"
    _reject_links(manifest_path, root=root)
    manifest = _read_json(manifest_path)
    _check_profile(manifest, profile_toml)
    _check_security(manifest)

    files = manifest.get("files")
    if not isinstance(files, dict) or set(files) != REQUIRED_FILES:
        actual = sorted(files) if isinstance(files, dict) else None
        raise ContractError(
            "files must contain exactly the typed boot-chain roles "
            f"{sorted(REQUIRED_FILES)!r}; got {actual!r}"
        )
    digests = manifest.get("sha256", {})
    if digests is None:
        digests = {}
    if not isinstance(digests, dict):
        raise ContractError("sha256 must be an object when present")

    checked: dict[str, dict[str, Any]] = {}
    for key in sorted(REQUIRED_FILES):
        relative = _relative_path(files[key], key)
        path = root / relative
        _reject_links(path, root=root)
        expected_directory = key == "esp"
        if expected_directory:
            if not path.is_dir():
                raise ContractError(f"files.{key} must name a directory")
            boot = path / "EFI" / "BOOT" / "BOOTAA64.EFI"
            _reject_links(boot, root=root)
            if not boot.is_file() or boot.stat().st_size == 0:
                raise ContractError("ESP must contain a non-empty EFI/BOOT/BOOTAA64.EFI")
            size = sum(child.stat().st_size for child in path.rglob("*") if child.is_file())
        else:
            if not path.is_file():
                raise ContractError(f"files.{key} must name a regular file")
            size = path.stat().st_size
            if size <= 0:
                raise ContractError(f"files.{key} is empty")
        actual = _sha256(path) if path.is_file() else None
        expected = digests.get(key)
        if expected is not None:
            if not isinstance(expected, str) or len(expected) != 64:
                raise ContractError(f"sha256.{key} must be a 64-character hex digest")
            if any(char not in "0123456789abcdefABCDEF" for char in expected):
                raise ContractError(f"sha256.{key} is not hexadecimal")
            if actual is None or actual.lower() != expected.lower():
                raise ContractError(f"sha256 mismatch for {key}")
        checked[key] = {"path": relative.as_posix(), "bytes": size, "sha256": actual}

    # A static audit can establish input completeness only.  It cannot turn a
    # manifest into proof that DarwinBoot, launchd, SpringBoard, or touch ran.
    return {
        "schema": 1,
        "profile": PROFILE,
        "backend": manifest["backend"],
        "staticReady": True,
        "guestBootVerified": False,
        "appleBootAuthorizationVerified": False,
        "security": {
            **REQUIRED_SECURITY,
            "textFixups": [],
        },
        "files": checked,
        "evidenceRequired": [
            "ios27-native-host",
            "apple-boot-root-authorization",
            "darwinboot-handoff",
            "xnu-launchd",
            "springboard-visible",
            "guest-touch-roundtrip",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="directory containing unixnu-guest.json")
    parser.add_argument("--profile-toml", type=Path, help="matching UniXNU profile.toml; text_fixups must be empty")
    parser.add_argument("--output", type=Path, help="write the audit report as JSON")
    args = parser.parse_args()
    try:
        report = audit(args.root, args.profile_toml)
    except ContractError as exc:
        report = {
            "schema": 1,
            "staticReady": False,
            "guestBootVerified": False,
            "appleBootAuthorizationVerified": False,
            "error": str(exc),
        }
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
