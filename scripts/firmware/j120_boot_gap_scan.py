#!/usr/bin/env python3
"""Report all known J120/iPadOS 17 boot blockers in one static pass.

This is a fail-closed source and receipt scanner. It does not decrypt or
personalize an IPSW, send a TSS request, verify an Image4 ticket, launch QEMU,
or change the modern boot admission gate. Its report is useful for deciding
which implementation work can proceed before spending a native run; a clean
report would still not prove an Apple boot, SpringBoard, or guest touch.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from j120_fixture_receipt import validate_receipt
import j120_dart_fixture_receipt


PROFILE = {
    "product": "iPad7,1",
    "version": "17.7.11",
    "build": "21H461",
    "board": "j120ap",
    "chipId": "0x8011",
    "boardId": "0x0c",
}

QEMU_SOURCE_PIN = "9b73f1542ce55f7e14e933efb3cdd7079621731d"
QEMU_BINARY_SHA256 = "3c163b79ad355c852f1526be2b921c88fb4ff09d6a60949a3bead9015fa8640c"
FIXTURE_MARKER = "J120 peripheral fixture: PASS (QOM/MMIO/UART/AIC/AIC1/WDT/reset)"
FIXTURE_COMMAND = (
    "qemu-system-aarch64.exe -machine j120-peripheral-probe -S -m 64M "
    "-display none -monitor none -serial none -no-reboot -accel tcg"
)
CONTRACT_VERSION = "j120-boot-gap-scan-v2"
DART_PROFILE = "j120-dart-mapper-fixture-v1"


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return ""
    return digest.hexdigest()


def _strip_c_comments(text: str) -> str:
    """Remove C/C++ comments before looking for board registration tokens."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\r\n]*", "", text)


def _qemu_board_registration(qemu_source: Path) -> dict[str, Any]:
    """Return conservative source evidence for a real J120 machine.

    Names in comments, fixture descriptions and generated text are not machine
    registration.  Require a non-commented machine declaration and a source
    token for T8011 in the same scanned board tree.  This remains source
    evidence only; it never upgrades the Apple boot gate.
    """
    board_dir = qemu_source / "hw/arm/apple-silicon"
    source_files = sorted(board_dir.glob("*.c")) if board_dir.is_dir() else []
    clean_sources = {
        path.name: _strip_c_comments(_read(path)) for path in source_files
    }
    t8011_files = [name for name, text in clean_sources.items()
                   if re.search(r"\bt8011\b", text, re.IGNORECASE)]
    registration_files: list[str] = []
    registration_pattern = re.compile(
        r"^\s*(?:DEFINE_MACHINE\s*\(\s*\"[^\"]*j120[^\"]*\"|"
        r"MACHINE_TYPE_NAME\s*\(\s*\"[^\"]*j120[^\"]*\"|"
        r"#define\s+TYPE_[A-Z0-9_]*J120)", re.IGNORECASE | re.MULTILINE
    )
    meson = _strip_c_comments(_read(board_dir / "meson.build"))
    for name, text in clean_sources.items():
        # The generic peripheral probe deliberately uses a J120-shaped test
        # machine name, but it is not a board model. Exclude it before source
        # evidence is summarized so an opt-in fixture cannot relax the boot
        # gate by containing the target tokens.
        if name.lower().startswith("j120-peripheral-probe"):
            continue
        if registration_pattern.search(text) and \
                re.search(r"['\"]" + re.escape(name) + r"['\"]", meson):
            registration_files.append(name)
    return {
        "t8011SourceFiles": t8011_files,
        "j120RegistrationFiles": registration_files,
        "hasT8011Source": bool(t8011_files),
        "hasJ120Registration": bool(registration_files),
        "hasRealJ120": bool(t8011_files and registration_files),
    }


def _modern_stock_gate_is_explicit(modern_text: str) -> bool:
    """Require the actual stock-profile branch and failure code, not comments."""
    match = re.search(
        r"static\s+NSArray<NSString\s*\*>\s*\*\s*ONFModernQEMUArguments\b.*",
        modern_text,
        flags=re.DOTALL,
    )
    if not match:
        return False
    body = _strip_c_comments(match.group(0))
    return all(token in body for token in (
        "ONFModernIsStockIPadOS17(manifest)",
        "ONFModernFailure(",
        "没有匹配的 j120ap/T8011 QEMU 设备",
        ", 37);",
        "return nil;",
    ))
def _blocker(identifier: str, summary: str, evidence: str,
             paths: list[str] | None = None,
             required: list[str] | None = None,
             status: str = "absent") -> dict[str, Any]:
    return {
        "id": identifier,
        "severity": "blocking",
        "status": status,
        "summary": summary,
        "reason": evidence,
        "requiredEvidence": required or [],
        "sourcePaths": paths or [],
    }


def scan(repo_root: Path, qemu_source: Path | None = None,
         fixture_receipt: Path | None = None,
         boot_input: Path | None = None,
         dart_receipt: Path | None = None) -> dict[str, Any]:
    """Scan source and optional receipts without authorizing a launch."""
    repo_root = repo_root.resolve()
    blockers: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []

    modern = repo_root / "firmware/ios/ModernFirmwareBackend.inc"
    modern_text = _read(modern)
    if _modern_stock_gate_is_explicit(modern_text):
        blockers.append(_blocker(
            "modern-backend-explicit-reject",
            "The app-side launcher rejects the selected stock iPadOS 17 profile.",
            "ModernFirmwareBackend returns failure 37 until a matching j120ap/T8011 device and Apple boot inputs are available.",
            [str(modern.relative_to(repo_root))],
            ["a real matching machine and the verifier result consumed by the launch gate"],
        ))
    else:
        blockers.append(_blocker(
            "modern-backend-gate-unrecognized",
            "The selected stock iPadOS 17 launch gate could not be verified from source.",
            "Fail closed: an unrecognized launch gate is not treated as permission to boot.",
            [str(modern.relative_to(repo_root))],
            ["reviewed fail-closed launch admission"],
        ))

    contract = repo_root / "scripts/firmware/apple_boot_chain_contract.py"
    contract_text = _read(contract)
    if '"launchAllowed": False' in contract_text and \
            '"appleBootAuthorizationVerified": False' in contract_text:
        blockers.append(_blocker(
            "boot-authorization-not-consumed",
            "Apple boot authorization is not consumed by the launch gate.",
            "The contract explicitly keeps launchAllowed and appleBootAuthorizationVerified false. This proves the selected path is fail-closed; it does not claim that no verifier exists elsewhere in the repository.",
            [str(contract.relative_to(repo_root))],
            ["native Apple-root validation of IM4M, component signatures and identity/nonce binding, consumed by the launcher"],
        ))
    else:
        blockers.append(_blocker(
            "boot-contract-unrecognized",
            "The Apple boot admission contract could not be verified as fail-closed.",
            "Fail closed: unknown admission behavior cannot be treated as secure authorization.",
            [str(contract.relative_to(repo_root))],
            ["reviewed fail-closed Apple Image4 admission"],
        ))

    if qemu_source is None:
        blockers.append(_blocker(
            "no-j120-t8011-machine",
            "No pinned QEMU source tree was supplied for the board-model scan.",
            "A source omission cannot establish that a T8011/J120 machine exists.",
            required=["pinned QEMU source and registered machine evidence"],
        ))
        machine_status = "absent"
    else:
        qemu_source = qemu_source.resolve()
        board_scan = _qemu_board_registration(qemu_source)
        source_names = [path.name for path in
                        (qemu_source / "hw/arm/apple-silicon").glob("*.c")]
        has_t8011 = board_scan["hasT8011Source"]
        has_real_j120 = board_scan["hasRealJ120"]
        fixture_only = "j120-peripheral-probe.c" in source_names and not has_real_j120
        if not has_real_j120:
            detail = (
                "The source contains only a test-only generic peripheral fixture; it does not register a T8011/J120 board."
                if fixture_only else
                "No non-commented J120 machine registration paired with T8011 source was found in the scanned Apple Silicon board inputs; this limited scan is not proof that no model exists in unscanned generated or external inputs."
            )
            blockers.append(_blocker(
                "no-j120-t8011-machine",
                "The pinned QEMU board-registration scan found no matching T8011/J120 machine model.",
                detail,
                ["hw/arm/apple-silicon/meson.build", "hw/arm/Kconfig"],
                ["registered J120 board, T8011 CPU/reset path, matching ADT and authenticated boot path"],
                "fixture_only" if fixture_only else "absent",
            ))
            machine_status = "fixture_only" if fixture_only else "absent"
        else:
            machine_status = "present_unverified"
            observations.append({
                "id": "t8011-j120-source-names-present",
                "evidence": "A non-commented J120 machine registration and T8011 source token were found; this is source evidence only, not proof of register behavior or boot.",
                "registrationFiles": board_scan["j120RegistrationFiles"],
                "t8011SourceFiles": board_scan["t8011SourceFiles"],
            })

    fixture_status = "none"
    fixture_binding = "absent"
    if fixture_receipt is None:
        observations.append({
                "id": "peripheral-fixture-not-provided",
            "evidence": "No native fixture receipt was supplied.",
        })
    else:
        try:
            raw_receipt = json.loads(fixture_receipt.read_text(encoding="utf-8-sig"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            raw_receipt = None
        artifact_root = fixture_receipt.parent.parent \
            if fixture_receipt.parent.name.startswith("qemu-smoke-") \
            else fixture_receipt.parent
        validation = validate_receipt(fixture_receipt, artifact_root=artifact_root)
        receipt = validation.get("receipt") if isinstance(validation.get("receipt"), dict) \
            else raw_receipt
        if raw_receipt is None and not receipt:
            receipt = None
        if not receipt and isinstance(raw_receipt, dict):
            receipt = raw_receipt
        if not isinstance(receipt, dict):
            blockers.append(_blocker(
                "fixture-receipt-invalid",
                "The supplied peripheral fixture receipt is unreadable.",
                "A malformed receipt cannot establish even local peripheral evidence.",
                [str(fixture_receipt)],
                ["a complete native fixture receipt bound to the QEMU executable and exact run"],
            ))
        else:
            # A receipt is evidence only when the shared validator ties it to
            # the pinned source, binary, machine-help output and stderr marker.
            binding_checks = validation.get("checks", {})
            fixture_binding = validation.get("binding", "unverified")
            profile = validation.get("derived", {}).get("profile", "j120-wdt-fixture-v4")
            legacy_negative = receipt.get("guestCpuModel") == "generic Cortex-A57" and \
                receipt.get("guestVcpuRun") is False and \
                receipt.get("appleFirmwareLoaded") is False and \
                receipt.get("appleBootAuthorization") is False and \
                receipt.get("signatureChecksModified") is False and \
                receipt.get("springBoardVisible") is False and \
                receipt.get("guestTouchRoundTrip") is False
            negative_keys = (
                "guestVcpuRun", "appleFirmwareLoaded", "appleBootAuthorization",
                "signatureChecksModified", "springBoardVisible", "guestTouchRoundTrip",
            )
            legacy_claim_present = any(key in receipt for key in negative_keys)
            is_supported_profile = profile in ("j120-wdt-fixture-v4", "j120-i2c-fixture-v1")
            if legacy_claim_present and not legacy_negative:
                fixture_status = "conflict"
                blockers.append(_blocker(
                    "fixture-receipt-conflict",
                    "The supplied fixture receipt has conflicting or incomplete state.",
                    "A receipt with missing or contradictory negative fields is not accepted as peripheral-only evidence.",
                    [str(fixture_receipt)],
                    ["explicit false values for guest execution, Apple firmware/authorization, SpringBoard and touch"],
                    "conflict",
                ))
            elif is_supported_profile and (legacy_negative or profile == "j120-i2c-fixture-v1"):
                fixture_status = "fixture_only" if fixture_binding == "bound" else "unverified"
                observations.append({
                    "id": "fixture-is-peripheral-only",
                    "evidence": "The bound receipt proves a generic Cortex-A57 peripheral fixture only; guest execution, SpringBoard and touch remain false.",
                    "path": str(fixture_receipt),
                    "profile": profile,
                    "binding": fixture_binding,
                    "bindingChecks": binding_checks,
                    "derived": validation.get("derived", {}),
                })
            else:
                fixture_status = "unverified"
            if fixture_binding == "bound" and fixture_status == "fixture_only":
                blockers.append(_blocker(
                    "only-generic-peripheral-fixture",
                    "The successful fixture is not an Apple guest boot.",
                    "Its bound receipt keeps guestVcpuRun, Apple firmware, SpringBoard and guestTouchRoundTrip false.",
                    [str(fixture_receipt)],
                    ["a same-run authorized Apple boot and guest execution evidence"],
                    "fixture_only",
                ))
            elif fixture_status == "unverified":
                blockers.append(_blocker(
                    "fixture-receipt-unbound",
                    "The supplied peripheral receipt is not provenance-bound or has an unsupported profile.",
                    "The receipt does not match a supported fixture profile with verified binary, machine, log and source evidence.",
                    [str(fixture_receipt)],
                    ["a receipt bound to the pinned QEMU source, binary, exact machine and run marker"],
                    "unverified",
                ))

    dart_status = "none"
    dart_binding = "absent"
    dart_observation: dict[str, Any] | None = None
    if dart_receipt is not None:
        try:
            dart_validation = j120_dart_fixture_receipt.validate(dart_receipt)
        except (OSError, UnicodeError, ValueError, json.JSONDecodeError):
            dart_validation = {"binding": "unverified", "checks": {}, "derived": {}, "receipt": {}}
        dart_binding = dart_validation.get("binding", "unverified")
        dart_payload = dart_validation.get("receipt", {})
        dart_status = "fixture_only" if dart_binding == "bound" else "unverified"
        dart_observation = {
            "id": "dart-mapper-fixture-is-peripheral-only",
            "evidence": (
                "The bound receipt exercises generic Apple DART mapper behavior only; "
                "it does not establish a T8011 board, guest execution, SpringBoard or touch."
            ),
            "path": str(dart_receipt),
            "profile": dart_payload.get("artifact") if isinstance(dart_payload, dict) else None,
            "binding": dart_binding,
            "bindingChecks": dart_validation.get("checks", {}),
            "derived": dart_validation.get("derived", {}),
        }
        if dart_binding == "bound" and dart_payload.get("artifact") == DART_PROFILE:
            observations.append(dart_observation)
        else:
            blockers.append(_blocker(
                "dart-fixture-receipt-unbound",
                "The supplied DART mapper receipt is not provenance-bound.",
                "The receipt does not match the archived DART binary, DT geometry, source snapshot and positive/negative run metadata.",
                [str(dart_receipt)],
                ["a bound Windows-native DART mapper fixture receipt"],
                "unverified",
            ))

    if boot_input is None:
        blockers.append(_blocker(
            "boot-inputs-not-authorized",
            "No prepared Apple boot-input directory was supplied.",
            "The scanner cannot treat a downloaded IPSW or a ticket-shaped JSON file as an authorized boot input.",
            required=["exact BuildIdentity-bound files plus genuine Apple authorization verified by a trusted native verifier"],
        ))
        firmware_inputs = "missing"
    elif not boot_input.exists():
        blockers.append(_blocker(
            "boot-inputs-unreadable",
            "The supplied Apple boot-input path does not exist.",
            "A nonexistent path cannot establish even static component readiness.",
            [str(boot_input.resolve())],
            ["an existing directory containing the exact BuildIdentity-bound components"],
            "missing",
        ))
        firmware_inputs = "missing"
    else:
        blockers.append(_blocker(
            "boot-inputs-not-authorized",
            "Prepared files are not admitted as an authorized Apple boot input.",
            "This static scanner does not cryptographically verify an Apple IM4M ticket or connect verifier output to the launch path.",
            [str(boot_input.resolve()), str(contract.relative_to(repo_root))],
            ["native Apple-root verification of the exact J120 identity/ticket, consumed by the app before launch"],
            "static_unverified",
        ))
        observations.append({
            "id": "boot-input-deferred",
            "evidence": "Boot-input directory exists and is recorded as statically ready for a separate fail-closed contract audit; this scanner never authorizes it.",
            "path": str(boot_input.resolve()),
        })
        firmware_inputs = "static_ready"

    # No receipt accepted by this scanner can stand in for the same-run guest
    # execution chain. In particular, CPU entry, a synthetic ROM, a frame, or
    # an input queued at the host is not an Apple guest result.
    blockers.extend([
        _blocker("no-apple-iboot-kernel-handoff",
                 "There is no same-run Apple iBoot-to-kernel handoff evidence.",
                 "The current native test executes no guest instructions and the source path has no registered J120 boot machine.",
                 ["docs/apple-boot-chain-contract.md", "firmware/engine/j120-peripheral-probe.c"],
                 ["authenticated iBoot handoff and kernel entry bound to this guest run"]),
        _blocker("no-xnu-launchd",
                 "There is no same-run XNU and launchd boot evidence.",
                 "No accepted guest boot log/receipt proves XNU and launchd for the selected BuildIdentity.",
                 ["docs/apple-boot-chain-contract.md"],
                 ["XNU startup and guest launchd evidence from the same authorized run"]),
        _blocker("no-springboard",
                 "SpringBoard has not been proven visible for this guest.",
                 "A host-rendered frame or a peripheral fixture marker does not prove the guest SpringBoard process or its pixels.",
                 ["docs/apple-boot-chain-contract.md"],
                 ["guest SpringBoard process and visible guest frame bound to the same run"]),
        _blocker("no-consumed-guest-touch",
                 "No guest touch round-trip has been proven.",
                 "No same-run evidence shows a host touch consumed by the guest SpringBoard.",
                 ["docs/apple-boot-chain-contract.md"],
                 ["a touch event consumed by the verified guest SpringBoard in the same run"]),
    ])

    return {
        "schema": 2,
        "contractVersion": CONTRACT_VERSION,
        "scanner": {
            "path": str(Path(__file__).resolve()),
            "sha256": _sha256_file(Path(__file__)),
        },
        "validator": {
            "path": str((Path(__file__).with_name("j120_fixture_receipt.py")).resolve()),
            "sha256": _sha256_file(Path(__file__).with_name("j120_fixture_receipt.py")),
        },
        "evidenceScope": "static-j120-capability-gap-scan",
        "targetProfile": PROFILE,
        "capabilities": {
            "j120MachineModel": machine_status,
            "appleRootVerifier": "absent",
            "modernBackendGate": "explicit_reject" if any(
                entry["id"] == "modern-backend-explicit-reject" for entry in blockers
            ) else "unknown",
            "firmwareInputs": firmware_inputs,
            "fixtureRun": fixture_status,
            "fixtureReceiptBinding": fixture_binding,
            "guestBoot": "unverified",
            "springBoard": "unverified",
            "touch": "unverified",
            "dartMapperFixture": dart_status,
            "dartMapperReceiptBinding": dart_binding,
        },
        "launchAllowed": False,
        "appleFirmwareBootVerified": False,
        "appleBootAuthorizationVerified": False,
        "guestBootVerified": False,
        "springBoardVisible": False,
        "guestTouchRoundTrip": False,
        "releaseEligible": False,
        "blockerCount": len(blockers),
        "blockers": blockers,
        "observations": observations,
        "dartMapperObservation": dart_observation,
        "nextEvidenceRequired": [
            "matching T8011/J120 machine with faithful reset/peripheral behavior",
            "native Apple-root IMG4/CMS/IM4M verification consumed by launch admission",
            "same-run iBoot-to-XNU/launchd handoff",
            "visible SpringBoard and consumed guest touch",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--qemu-source", type=Path)
    parser.add_argument("--fixture-receipt", type=Path)
    parser.add_argument("--dart-receipt", type=Path,
                        help="optional bound J120 DART mapper fixture receipt")
    parser.add_argument("--boot-input", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = scan(args.repo, args.qemu_source, args.fixture_receipt, args.boot_input,
                  args.dart_receipt)
    data = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(data, encoding="utf-8")
    print(data, end="")
    return 2 if report["blockerCount"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
