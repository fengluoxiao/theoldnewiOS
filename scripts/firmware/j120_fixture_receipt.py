#!/usr/bin/env python3
"""Validate the provenance of the native J120 peripheral-fixture receipt.

The JSON receipt is a claim.  This module only returns ``bound`` after it has
checked the bounded artifact directory, recomputed the QEMU executable digest,
read the real machine-help output and counted the success marker in stderr.
It never authorizes Apple firmware, changes signature policy, or reports a
guest boot.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
from typing import Any


QEMU_SOURCE_PIN = "9b73f1542ce55f7e14e933efb3cdd7079621731d"
QEMU_BINARY_SHA256 = "3c163b79ad355c852f1526be2b921c88fb4ff09d6a60949a3bead9015fa8640c"
QEMU_BINARY_REL = Path("build/qemu-system-aarch64.exe")
RECEIPT_REL = Path("qemu-smoke-wdt-v4/native-fixture-run-receipt.json")
LOG_REL = Path("qemu-smoke-wdt-v4/fixture.stderr.txt")
MACHINE_HELP_REL = Path("qemu-smoke-wdt-v4/machine-help.txt")
MACHINE_HELP_STDERR_REL = Path("qemu-smoke-wdt-v4/machine-help.stderr.txt")
I2C_RECEIPT_REL = Path("qemu-smoke-i2c-v1/native-fixture-run-receipt.json")
I2C_BINARY_REL = Path("qemu-smoke-i2c-v1/qemu-system-aarch64.exe")
I2C_LOG_REL = Path("qemu-smoke-i2c-v1/fixture.stderr.txt")
I2C_MACHINE_HELP_REL = Path("qemu-smoke-i2c-v1/machine-help.txt")
I2C_SOURCE_REL = Path("qemu-smoke-i2c-v1/source")
I2C_BINARY_SHA256 = "be8eb1d4286c84d38aa5ca30d6010a5b2cf6e158cd93f628c916b369be7e5d00"
I2C_SOURCE_SHA256 = {
    "hw/arm/Kconfig": "364e760e59e444c5d94684116b0a96f341fc0744b9180c64366f7008baff934c",
    "hw/i2c/Kconfig": "f1b9cc9d1cd30e54f8512d8ac91479449fa0c524aeb8836803535cc15aa90dfd",
    "hw/i2c/meson.build": "fc20a4f7dc68a6c391d8a7ab4e2f178fea4014c852fc5eee69cd4794f87a69b0",
    "hw/arm/apple-silicon/j120-peripheral-probe.c": "23096a5f1793b5bed9fb9eb12fe96d4394d31d6986d37694663620a5fdc0116c",
    "include/hw/arm/apple-silicon/j120-peripheral-probe.h": "652864d59a7e4b444e53777020192ff3e8aba767f7453fa5a729f267c8abc700",
}
WDT_PROFILE = "j120-wdt-fixture-v4"
I2C_PROFILE = "j120-i2c-fixture-v1"
I2C_MARKER = "J120 peripheral fixture: PASS (QOM/MMIO/UART/I2C/AIC/AIC1/WDT/reset)"
J120_DT_AUDIT_SHA256 = "7cbc7f936e7e5f15158bc7cbf66e5246be0dd5529605b4fe229e55ceb057396a"
FIXTURE_MARKER = "J120 peripheral fixture: PASS (QOM/MMIO/UART/AIC/AIC1/WDT/reset)"
EXPECTED_QOM = {
    "Apple AIC", "Apple AIC1 timebase", "Samsung UART", "Apple WDT",
}
EXPECTED_MMIO = {
    "UART RX IRQ/FIFO/non-FIFO/reset",
    "AIC IRQ routing and pending",
    "AIC1 timebase progression",
    "WDT IRQ4 threshold, active-line cold-reset deassertion, scratch retention, re-arm, W1C",
}
FIXTURE_COMMAND = (
    "qemu-system-aarch64.exe -machine j120-peripheral-probe -S -m 64M "
    "-display none -monitor none -serial none -no-reboot -accel tcg"
)
MAX_JSON_BYTES = 64 * 1024
MAX_TEXT_BYTES = 1 * 1024 * 1024
MAX_BINARY_BYTES = 128 * 1024 * 1024


def _safe_child(root: Path, relative: Path, max_bytes: int) -> tuple[Path | None, bool]:
    """Resolve a regular child inside root and reject links/oversized files."""
    if _is_link(root):
        return None, False
    root = root.resolve()
    candidate = root.joinpath(relative)
    try:
        resolved = candidate.resolve(strict=True)
        if os.path.commonpath((str(root), str(resolved))) != str(root):
            return None, False
    except (OSError, ValueError):
        return None, False
    current = root
    try:
        parts = relative.parts
        for part in parts:
            current = current / part
            if _is_link(current):
                return None, False
        if not resolved.is_file() or resolved.stat().st_size > max_bytes:
            return None, False
    except OSError:
        return None, False
    return resolved, True


def _is_link(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(path, "is_junction", None)
    return bool(is_junction and is_junction())


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        if path.stat().st_size > MAX_JSON_BYTES:
            return None
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _machine_names(text: str) -> list[str]:
    names: list[str] = []
    in_list = False
    for line in text.splitlines():
        line = line.strip()
        if line == "Supported machines are:":
            in_list = True
            continue
        if not in_list or not line:
            continue
        names.append(line.split(None, 1)[0])
    return names


def _string_list(value: Any) -> list[str] | None:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        return None
    return value


def _default_artifact_root(receipt_path: Path) -> Path:
    if receipt_path.parent.name.startswith("qemu-smoke-"):
        return receipt_path.parent.parent
    return receipt_path.parent


def _hash_claims(value: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(value, list):
        return {}
    claims: dict[str, dict[str, Any]] = {}
    for item in value:
        if not isinstance(item, dict):
            return {}
        name, digest = item.get("path"), item.get("sha256")
        if not isinstance(name, str) or name in claims or not isinstance(digest, str):
            return {}
        claims[name] = {**item, "sha256": digest.lower()}
    return claims


def _validate_i2c_snapshot(root: Path, receipt: dict[str, Any]) -> tuple[bool, bool]:
    changed = _hash_claims(receipt.get("changedSource"))
    snapshot = _hash_claims(receipt.get("sourceSnapshot"))
    change_claim_matches = {name: item["sha256"] for name, item in changed.items()} == I2C_SOURCE_SHA256
    if {name: item["sha256"] for name, item in snapshot.items()} != I2C_SOURCE_SHA256:
        return change_claim_matches, False
    for name, digest in I2C_SOURCE_SHA256.items():
        path, ok = _safe_child(root, I2C_SOURCE_REL / name, MAX_TEXT_BYTES)
        if not ok or path is None or _sha256(path) != digest or \
                type(snapshot[name].get("bytes")) is not int or \
                snapshot[name]["bytes"] != path.stat().st_size:
            return change_claim_matches, False
    return change_claim_matches, True


def _validate_i2c_receipt(receipt_input: Path, artifact_root: Path) -> dict[str, Any]:
    checks: dict[str, bool] = {}
    derived: dict[str, Any] = {
        "artifactRoot": str(artifact_root),
        "sourceSnapshotRoot": str(artifact_root / I2C_SOURCE_REL),
        "profile": I2C_PROFILE,
    }
    expected_receipt, receipt_file_ok = _safe_child(artifact_root, I2C_RECEIPT_REL, MAX_JSON_BYTES)
    receipt_path = receipt_input.resolve()
    receipt = _read_json(expected_receipt) if receipt_file_ok and expected_receipt is not None \
        and receipt_path == expected_receipt else None
    checks["receiptPath"] = receipt is not None
    if receipt is None:
        return {"binding": "unverified", "checks": checks, "derived": derived, "receipt": {}}
    checks["scope"] = isinstance(receipt.get("scope"), str) and \
        receipt["scope"].startswith("Windows-native pinned QEMU generic Cortex-A57 peripheral fixture only")
    checks["profileClaim"] = receipt.get("artifact") == I2C_PROFILE
    checks["qemuSourcePinClaim"] = receipt.get("qemuCommit") == QEMU_SOURCE_PIN
    dt_audit = receipt.get("dtAudit")
    checks["dtAuditDigest"] = isinstance(dt_audit, dict) and \
        str(dt_audit.get("sha256", "")).lower() == J120_DT_AUDIT_SHA256
    checks["exactCommand"] = receipt.get("exactCommand") == FIXTURE_COMMAND
    checks["exitCodeClaim"] = type(receipt.get("exitCode")) is int and receipt.get("exitCode") == 0
    binary, binary_ok = _safe_child(artifact_root, I2C_BINARY_REL, MAX_BINARY_BYTES)
    checks["binaryPresent"] = binary_ok
    if binary_ok and binary is not None:
        actual_hash = _sha256(binary)
        derived["qemuBinarySha256Actual"] = actual_hash
        binary_claim = receipt.get("binary")
        checks["binarySha256"] = isinstance(binary_claim, dict) and \
            isinstance(binary_claim.get("sha256"), str) and \
            binary_claim["sha256"].lower() == actual_hash and \
            actual_hash == I2C_BINARY_SHA256 and \
            type(binary_claim.get("bytes")) is int and \
            binary_claim.get("bytes") == binary.stat().st_size
    else:
        checks["binarySha256"] = False
    log, log_ok = _safe_child(artifact_root, I2C_LOG_REL, MAX_TEXT_BYTES)
    help_file, help_ok = _safe_child(artifact_root, I2C_MACHINE_HELP_REL, MAX_TEXT_BYTES)
    checks["logPresent"] = log_ok
    checks["machineHelpPresent"] = help_ok
    marker_count = 0
    warning_count = 0
    if log_ok and log is not None:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
        marker_count = sum(1 for line in lines if line.strip() == f"info: {I2C_MARKER}")
        warning_count = sum(1 for line in lines if line.lstrip().startswith("warning:"))
    machine_names: list[str] = []
    if help_ok and help_file is not None:
        machine_names = _machine_names(help_file.read_text(encoding="utf-8", errors="replace"))
    derived["markerLineCount"] = marker_count
    derived["warningCount"] = warning_count
    derived["machineHelpNames"] = machine_names
    checks["marker"] = marker_count == 1 and receipt.get("successMarker") == I2C_MARKER
    checks["machineList"] = machine_names == ["j120-peripheral-probe", "none"]
    try:
        checks["changedSourceHashes"], checks["sourceSnapshotHashes"] = _validate_i2c_snapshot(
            artifact_root, receipt)
    except OSError:
        checks["sourceSnapshotHashes"] = False
    i2c = receipt.get("i2c")
    checks["i2cGeometry"] = isinstance(i2c, dict) and i2c.get("controllers") == 4 and \
        i2c.get("compatible") == "i2c,t8011" and i2c.get("interrupts") == [230, 231, 232, 233] and \
        i2c.get("registerWindows") == [f"{0x20a110000 + i * 0x1000:#x}/0x1000" for i in range(4)]
    limitations = receipt.get("limitations")
    checks["guestNegativeScope"] = isinstance(limitations, list) and any(
        isinstance(item, str) and "no T8011/Hurricane-Zephyr CPU model" in item for item in limitations
    ) and all(
        receipt.get(field, False) is False for field in (
            "guestVcpuRun", "appleFirmwareLoaded", "appleBootAuthorization", "signatureChecksModified",
            "t8011MachinePresent", "springBoardVisible", "guestTouchRoundTrip",
        )
    )
    binding = "bound" if all(checks.values()) else "unverified"
    return {"binding": binding, "checks": checks, "derived": derived, "receipt": receipt}


def validate_receipt(receipt_path: Path, artifact_root: Path | None = None,
                     qemu_source_root: Path | None = None) -> dict[str, Any]:
    """Return bounded receipt claims and independent provenance checks."""
    receipt_input = Path(receipt_path)
    artifact_input = Path(artifact_root) if artifact_root is not None \
        else _default_artifact_root(receipt_input)
    if _is_link(artifact_input):
        return {"binding": "unverified", "checks": {"artifactRoot": False},
                "derived": {"artifactRoot": str(artifact_input)}, "receipt": {}}
    artifact_root = artifact_input.resolve()
    if receipt_input.parent.name == I2C_RECEIPT_REL.parent.name:
        # The passed run archived both its executable and changed sources.
        # Never compare them to a live QEMU checkout that can accrue new work.
        return _validate_i2c_receipt(receipt_input, artifact_root)
    if qemu_source_root is None:
        qemu_source_root = artifact_root / "qemu-src"
    source_input = Path(qemu_source_root)
    source_expected = (artifact_root / "qemu-src").resolve()
    if _is_link(source_input) or source_input.resolve() != source_expected:
        return {"binding": "unverified", "checks": {"qemuSourceRoot": False},
                "derived": {"artifactRoot": str(artifact_root),
                             "qemuSourceRoot": str(source_input)}, "receipt": {}}
    qemu_source_root = source_expected
    checks: dict[str, bool] = {}
    derived: dict[str, Any] = {
        "artifactRoot": str(artifact_root),
        "qemuSourceRoot": str(qemu_source_root),
        "profile": WDT_PROFILE,
    }

    expected_receipt, receipt_file_ok = _safe_child(artifact_root, RECEIPT_REL, MAX_JSON_BYTES)
    receipt_path = receipt_input.resolve()
    receipt = _read_json(expected_receipt) if receipt_file_ok and expected_receipt is not None \
        and receipt_path == expected_receipt else None
    receipt_ok = receipt is not None
    checks["receiptPath"] = receipt_ok
    if receipt is None:
        return {"binding": "unverified", "checks": checks, "derived": derived, "receipt": {}}

    checks["scope"] = isinstance(receipt.get("scope"), str) and receipt["scope"].startswith(
        "Windows-native pinned QEMU generic Cortex-A57 J120 peripheral fixture"
    )
    checks["qemuSourcePinClaim"] = receipt.get("qemuSourcePin") == QEMU_SOURCE_PIN
    checks["qemuBinaryPath"] = receipt.get("qemuBinary") == str(QEMU_BINARY_REL).replace("\\", "/")
    checks["logPath"] = receipt.get("log") == str(LOG_REL).replace("\\", "/")
    checks["exactCommand"] = receipt.get("exactCommand") == FIXTURE_COMMAND
    checks["exitCodeClaim"] = type(receipt.get("exitCode")) is int and receipt.get("exitCode") == 0
    checks["guestCpuModel"] = receipt.get("guestCpuModel") == "generic Cortex-A57"
    checks["fixtureCompiled"] = receipt.get("nativeFixtureCompiled") is True
    checks["fixtureExecutedClaim"] = receipt.get("nativeFixtureExecuted") is True
    qom_realized = _string_list(receipt.get("qomRealized"))
    mmio_checked = _string_list(receipt.get("mmioChecked"))
    checks["qomRealized"] = qom_realized is not None and set(qom_realized) == EXPECTED_QOM
    checks["mmioChecked"] = mmio_checked is not None and set(mmio_checked) == EXPECTED_MMIO
    checks["guestNegativeFields"] = all(
        receipt.get(key) is False for key in (
            "guestVcpuRun", "appleFirmwareLoaded", "appleBootAuthorization",
            "signatureChecksModified", "springBoardVisible", "guestTouchRoundTrip",
        )
    )
    checks["testOnlyMachine"] = receipt.get("t8011MachinePresent", False) is False

    binary, binary_ok = _safe_child(artifact_root, QEMU_BINARY_REL, MAX_BINARY_BYTES)
    checks["binaryPresent"] = binary_ok
    if binary_ok and binary is not None:
        actual_hash = _sha256(binary)
        derived["qemuBinarySha256Actual"] = actual_hash
        checks["binarySha256"] = actual_hash == QEMU_BINARY_SHA256 and \
            receipt.get("qemuBinarySha256") == actual_hash
    else:
        checks["binarySha256"] = False

    log, log_ok = _safe_child(artifact_root, LOG_REL, MAX_TEXT_BYTES)
    help_file, help_ok = _safe_child(artifact_root, MACHINE_HELP_REL, MAX_TEXT_BYTES)
    checks["logPresent"] = log_ok
    checks["machineHelpPresent"] = help_ok
    marker_count = 0
    warning_count = 0
    machine_names: list[str] = []
    if log_ok and log is not None:
        try:
            log_lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
            marker_count = sum(1 for line in log_lines if line.strip() == f"info: {FIXTURE_MARKER}")
            warning_count = sum(1 for line in log_lines if line.lstrip().startswith("warning:"))
        except OSError:
            marker_count = 0
    if help_ok and help_file is not None:
        try:
            machine_names = _machine_names(help_file.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            machine_names = []
    derived["markerLineCount"] = marker_count
    derived["warningCount"] = warning_count
    derived["machineHelpNames"] = machine_names
    checks["marker"] = marker_count == 1 and receipt.get("exactSuccessMarker") == FIXTURE_MARKER and \
        receipt.get("successMarkerCount") == 1
    machine_list = _string_list(receipt.get("machineList"))
    claimed_names = [item.split(None, 1)[0] for item in machine_list if item.strip()] \
        if machine_list is not None else []
    checks["machineList"] = machine_list is not None and machine_names == claimed_names and \
        machine_names == ["j120-peripheral-probe", "none"]

    try:
        actual_head = subprocess.run(
            ["git", "-C", str(qemu_source_root), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        actual_head = ""
    derived["qemuSourceHead"] = actual_head
    checks["qemuSourceHead"] = actual_head == QEMU_SOURCE_PIN and checks["qemuSourcePinClaim"]
    try:
        status = subprocess.run(
            ["git", "-C", str(qemu_source_root), "status", "--porcelain", "--untracked-files=all"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout
        diff = subprocess.run(
            ["git", "-C", str(qemu_source_root), "diff", "--binary"],
            capture_output=True, timeout=20, check=True,
        ).stdout
        derived["sourceWorktreeDirty"] = bool(status.strip())
        derived["sourceDiffSha256"] = hashlib.sha256(diff).hexdigest()
    except (OSError, subprocess.SubprocessError):
        derived["sourceWorktreeDirty"] = None
        derived["sourceDiffSha256"] = None

    binding = "bound" if all(checks.values()) else "unverified"
    return {"binding": binding, "checks": checks, "derived": derived, "receipt": receipt}

