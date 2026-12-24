#!/usr/bin/env python3
"""Generate a conservative, source-backed J120/T8011 capability manifest.

This tool deliberately treats a matching source file as *not* being a validated
T8011 device. Only nodes covered by a bound, exact native fixture profile
receive fixture evidence. Every other node stays behind an explicit validation
gate. The manifest is intended to make a failed launch explainable before a
guest is started; it is not a boot loader and never relaxes signature checks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path
from typing import Any

import j120_fixture_receipt
import j120_dart_fixture_receipt
from j120_fixture_receipt import validate_receipt


SCHEMA = 3
CONTRACT_VERSION = "j120-capability-gate-v3"
# Exact fixture evidence.  Keep this list small and tied to the receipt rather
# than inferring success from a filename or from a QOM class existing.
_WDT_FIXTURE_NODES = {
    "/device-tree/arm-io/aic": "AIC IRQ routing and pending",
    "/device-tree/arm-io/aic-timebase": "AIC1 timebase progression",
    "/device-tree/arm-io/uart0": "Samsung UART RX IRQ/FIFO/reset",
    "/device-tree/arm-io/wdt": "WDT IRQ4/reset/scratch/re-arm/W1C",
}
_FIXTURE_NODES_BY_PROFILE = {
    j120_fixture_receipt.WDT_PROFILE: _WDT_FIXTURE_NODES,
    j120_fixture_receipt.I2C_PROFILE: {
        **_WDT_FIXTURE_NODES,
        **{f"/device-tree/arm-io/i2c{i}":
           f"Apple I2C{i} DT geometry/MMIO/IRQ/transfer/NACK/reset fixture" for i in range(4)},
    },
}
_DART_PROFILE = "j120-dart-mapper-fixture-v1"
_DART_FIXTURE_NODES = {
    "/device-tree/arm-io/dart-disp0":
        "Apple DART disp0 SID0/page-walk/fault/W1C/reset; DT secondary IRQs unrouted",
    "/device-tree/arm-io/dart-ave":
        "Apple DART AVE SID0/page-walk/fault/W1C/reset; DT secondary IRQs unrouted",
    "/device-tree/arm-io/dart-apcie0":
        "Apple DART APCIE0 SID0/page-walk/fault/W1C/reset; IRQ271 connected",
}

# A source implementation can be reused as a starting point, but the J120 DT
# geometry, reset values and interrupt semantics still need a T8011 fixture.
SOURCE_CANDIDATES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("aic,1", ("hw/intc/apple_aic.c",)),
    ("aic-timebase", ("hw/intc/apple-aic-timebase.c",)),
    ("wdt,t8011", ("hw/watchdog/apple_wdt.c",)),
    ("uart-1,samsung", ("hw/char/apple_uart.c",)),
    ("dart,t8011", ("hw/arm/apple-silicon/dart.c",)),
    ("nvme-mmu,t8011", ("hw/block/apple-silicon/nvme_mmu.c",)),
    ("gpio,t8011", ("hw/gpio/apple_gpio.c",)),
    ("i2c,t8011", ("hw/i2c/apple_i2c.c",)),
    ("spi-1,samsung", ("hw/ssi/apple_spi.c",)),
    ("usb-complex,t8011", ("hw/usb/apple_otg.c", "hw/usb/apple_typec.c")),
    ("disp0,t8011", (
        "hw/display/apple_displaypipe_v2.c",
        "hw/display/apple_displaypipe_v4.c",
    )),
    ("gpu,t8011", (
        "hw/display/apple-gfx.c",
        "hw/display/apple-gfx-mmio.c",
        "hw/arm/apple-silicon/gfx_asc_fw.c",
    )),
    ("apcie,t8011", ("hw/pci-host/apcie.c",)),
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _compat(node: dict[str, Any]) -> set[str]:
    return {str(item) for item in node.get("compatible", [])}


def _candidate_sources(node: dict[str, Any], qemu_source: Path) -> list[str]:
    path = str(node.get("path", ""))
    compatible = _compat(node)
    paths: list[str] = []
    if "iop,t8011" in compatible:
        if path.endswith("/aop"):
            candidates = ("hw/misc/apple-silicon/aop.c",)
        elif path.endswith("/sep"):
            candidates = ("hw/arm/apple-silicon/sep.c", "hw/arm/apple-silicon/sep-sim.c")
        elif path.endswith("/sio"):
            candidates = ("hw/dma/apple_sio.c",)
        else:
            candidates = ()
        paths.extend(candidate for candidate in candidates if (qemu_source / candidate).is_file())
    for token, candidates in SOURCE_CANDIDATES:
        if token in compatible or token == "aic-timebase" and node.get("path", "").endswith("/aic-timebase"):
            for candidate in candidates:
                if (qemu_source / candidate).is_file():
                    paths.append(candidate)
    return sorted(set(paths))


def parse_apple_dtb(path: Path) -> list[dict[str, Any]]:
    """Parse the decoded Apple DeviceTree blob into flattened node records."""
    raw = path.read_bytes()
    offset = 0
    flat: list[dict[str, Any]] = []

    def u32() -> int:
        nonlocal offset
        if offset + 4 > len(raw):
            raise ValueError("truncated Apple DeviceTree u32")
        value = struct.unpack_from("<I", raw, offset)[0]
        offset += 4
        return value

    def node(parent: str, depth: int) -> None:
        nonlocal offset
        if depth > 128:
            raise ValueError("Apple DeviceTree nesting is too deep")
        prop_count = u32()
        child_count = u32()
        if prop_count > 4096 or child_count > 4096:
            raise ValueError("unreasonable Apple DeviceTree node counts")
        props: dict[str, bytes] = {}
        for _ in range(prop_count):
            if offset + 36 > len(raw):
                raise ValueError("truncated Apple DeviceTree property header")
            name = raw[offset:offset + 32].split(b"\0", 1)[0].decode("ascii", "strict")
            offset += 32
            encoded_length = u32()
            size = encoded_length & 0x7FFFFFFF
            padded = (size + 3) & ~3
            if size > len(raw) - offset or padded > len(raw) - offset:
                raise ValueError(f"truncated Apple DeviceTree property {parent}/{name}")
            props[name] = raw[offset:offset + size]
            offset += padded
        label = props.get("name", b"").split(b"\0", 1)[0].decode("utf-8", "replace") or "<root>"
        node_path = (parent + "/" + label).replace("//", "/")
        compatibles = [value.decode("ascii", "replace") for value in props.get("compatible", b"").split(b"\0") if value]
        reg = props.get("reg", b"")
        ints = props.get("interrupts", b"")
        reg_size = len(reg) - (len(reg) % 4)
        ints_size = len(ints) - (len(ints) % 4)
        flat.append({
            "path": node_path,
            "compatible": compatibles,
            "reg_words_le": [f"0x{x:08x}" for x in struct.unpack("<" + "I" * (reg_size // 4), reg[:reg_size])] if reg_size else [],
            "interrupt_words_le": [f"0x{x:08x}" for x in struct.unpack("<" + "I" * (ints_size // 4), ints[:ints_size])] if ints_size else [],
        })
        for _ in range(child_count):
            node(node_path, depth + 1)

    node("", 0)
    if offset != len(raw):
        raise ValueError(f"unparsed Apple DeviceTree tail: {len(raw) - offset} bytes")
    return flat


def _validate_node_list(nodes: Any) -> list[dict[str, Any]]:
    if not isinstance(nodes, list) or not nodes:
        raise ValueError("audit has no selected_boot_hardware_nodes")
    validated: list[dict[str, Any]] = []
    seen: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("DeviceTree audit node is not an object")
        path = node.get("path")
        compatible = node.get("compatible", [])
        reg = node.get("reg_words_le", [])
        interrupts = node.get("interrupt_words_le", [])
        if not isinstance(path, str) or not path.startswith("/") or path in seen:
            raise ValueError("DeviceTree audit node path is invalid or duplicated")
        if not isinstance(compatible, list) or not all(isinstance(item, str) for item in compatible):
            raise ValueError("DeviceTree audit compatible list is invalid")
        if not isinstance(reg, list) or not all(isinstance(item, str) for item in reg):
            raise ValueError("DeviceTree audit reg list is invalid")
        if not isinstance(interrupts, list) or not all(isinstance(item, str) for item in interrupts):
            raise ValueError("DeviceTree audit interrupt list is invalid")
        seen.add(path)
        validated.append(node)
    return validated


def classify_node(node: dict[str, Any], qemu_source: Path,
                  fixture_nodes: dict[str, str] | None = None,
                  selected_paths: set[str] | None = None,
                  fixture_bound: bool | None = None) -> dict[str, Any]:
    # Keep the old source-level API for callers that only have a WDT-profile
    # boolean. Full reports pass the exact profile map above; a bare boolean
    # never grants the newer I2C paths.
    if fixture_nodes is None and fixture_bound:
        fixture_nodes = _WDT_FIXTURE_NODES
    path = str(node.get("path", ""))
    compatible = sorted(_compat(node))
    sources = _candidate_sources(node, qemu_source)

    selected = selected_paths is None or path in selected_paths
    if not selected:
        status = "untriaged_secondary_node"
        reason = "not one of the boot-focused nodes in the hardware audit selection"
    elif fixture_nodes is not None and path in fixture_nodes:
        status = "validated_fixture"
        reason = fixture_nodes[path]
    elif path in {"/device-tree", "/device-tree/cpus"}:
        status = "metadata_only"
        reason = "DT identity is recorded; no machine or CPU reset path is provided"
    elif any(item.startswith("apple,hurricane") for item in compatible):
        status = "missing_hurricane_cpu"
        reason = "no Apple Hurricane/Zephyr CPU class or reset handoff in pinned QEMU"
    elif "arm-io,t8011" in compatible:
        status = "missing_t8011_machine"
        reason = "no T8011 board/arm-io machine wires this DT into a guest"
    elif "pmgr1,t8011" in compatible or "nco,t8011" in compatible:
        status = "missing_t8011_model"
        reason = "J120 power/clock manager has no validated model"
    elif sources:
        status = "source_present_needs_t8011_validation"
        reason = "generic Apple source exists, but J120 register/reset/IRQ behavior is unvalidated"
    else:
        status = "missing_t8011_model"
        reason = "no pinned QEMU implementation matched this J120-compatible node"

    return {
        "path": path,
        "compatible": compatible,
        "boot_focus_selected": selected,
        "status": status,
        "reason": reason,
        "source_candidates": sources,
        "reg_words_le": list(node.get("reg_words_le", [])),
        "interrupt_words_le": list(node.get("interrupt_words_le", [])),
    }


def fixture_nodes_for_audit(validation: dict[str, Any], audit_sha256: str) -> dict[str, str]:
    profile = validation.get("derived", {}).get("profile")
    if validation.get("binding") != "bound" or not isinstance(profile, str):
        return {}
    if profile == j120_fixture_receipt.I2C_PROFILE and \
            audit_sha256 != j120_fixture_receipt.J120_DT_AUDIT_SHA256:
        return {}
    return _FIXTURE_NODES_BY_PROFILE.get(profile, {})


def dart_fixture_nodes_for_audit(validation: dict[str, Any], audit_sha256: str) -> dict[str, str]:
    if validation.get("binding") != "bound" or audit_sha256 != j120_fixture_receipt.J120_DT_AUDIT_SHA256:
        return {}
    return dict(_DART_FIXTURE_NODES) if validation.get("profile") == _DART_PROFILE else {}


def generate(audit_path: Path, qemu_source: Path, receipt_path: Path,
             device_tree_path: Path | None = None,
             dart_receipt_path: Path | None = None) -> dict[str, Any]:
    if audit_path.is_symlink() or not audit_path.is_file() or audit_path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("hardware audit path is not a bounded regular file")
    raw_audit = audit_path.read_bytes()
    audit_sha256 = hashlib.sha256(raw_audit).hexdigest()
    audit = json.loads(raw_audit.decode("utf-8"))
    root_compatible = set(audit.get("tree", {}).get("root_compatible", []))
    if not {"J120AP", "iPad7,1", "AppleARM"}.issubset(root_compatible):
        raise ValueError("audit is not bound to J120AP/iPad7,1/AppleARM")
    if not isinstance(audit.get("inputs", {}).get("decoded", {}).get("sha256"), str):
        raise ValueError("audit is missing the decoded DeviceTree digest")
    if not isinstance(audit.get("scope"), str) or not audit["scope"].startswith(
            "Apple CDN J120 DeviceTree"):
        raise ValueError("audit scope is not the Apple CDN J120 DeviceTree producer")
    artifact_root = receipt_path.parent.parent \
        if receipt_path.parent.name.startswith("qemu-smoke-") \
        else receipt_path.parent
    receipt_validation = validate_receipt(receipt_path, artifact_root=artifact_root,
                                          qemu_source_root=qemu_source)
    receipt = receipt_validation.get("receipt", {})
    if not isinstance(receipt, dict):
        receipt = {}
    receipt_bound = receipt_validation["binding"] == "bound"
    receipt_checks = receipt_validation["checks"]
    receipt_derived = receipt_validation.get("derived", {})
    fixture_profile = receipt_derived.get("profile", "unknown")
    fixture_nodes = fixture_nodes_for_audit(receipt_validation, audit_sha256)
    primary_fixture_nodes = dict(fixture_nodes)
    dart_validation: dict[str, Any] = {"binding": "absent", "checks": {}, "derived": {}, "receipt": {}}
    if dart_receipt_path is not None:
        dart_validation = j120_dart_fixture_receipt.validate(dart_receipt_path)
        dart_nodes = dart_fixture_nodes_for_audit(
            {"binding": dart_validation.get("binding"),
             "profile": dart_validation.get("receipt", {}).get("artifact")},
            audit_sha256)
        fixture_nodes.update(dart_nodes)
    else:
        dart_nodes = {}
    fixture_compiled = bool(receipt_bound and receipt_derived.get("machineHelpNames") ==
                            ["j120-peripheral-probe", "none"])
    fixture_executed = bool(receipt_bound and receipt_derived.get("markerLineCount") == 1)
    selected_nodes = _validate_node_list(audit.get("selected_boot_hardware_nodes"))
    selected_paths = {str(node["path"]) for node in selected_nodes}
    if device_tree_path:
        if device_tree_path.is_symlink() or not device_tree_path.is_file() or \
                device_tree_path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("decoded DeviceTree path is not a bounded regular file")
        if sha256(device_tree_path) != audit["inputs"]["decoded"]["sha256"]:
            raise ValueError("decoded DeviceTree digest does not match the audit")
    nodes = parse_apple_dtb(device_tree_path) if device_tree_path else selected_nodes
    if device_tree_path and not selected_paths.issubset({str(node.get("path", "")) for node in nodes}):
        raise ValueError("selected audit nodes are not present in decoded DeviceTree")
    classified = [classify_node(node, qemu_source, fixture_nodes=fixture_nodes,
                                selected_paths=selected_paths)
                  for node in nodes]

    blocked_reasons = [
        "no T8011/J120 machine is registered in the pinned QEMU",
        "no Hurricane/Zephyr CPU reset path is registered",
        "Apple firmware is not loaded or guest-executed",
        "Apple boot authorization and signature verification are not established",
    ]
    if not receipt.get("appleBootAuthorization", False):
        blocked_reasons.append("native fixture receipt appleBootAuthorization=false")
    if not receipt.get("guestVcpuRun", False):
        blocked_reasons.append("native fixture receipt guestVcpuRun=false")

    counts: dict[str, int] = {}
    for item in classified:
        counts[item["status"]] = counts.get(item["status"], 0) + 1

    return {
        "schema": SCHEMA,
        "contractVersion": CONTRACT_VERSION,
        "generator": {
            "path": str(Path(__file__).resolve()),
            "sha256": sha256(Path(__file__)),
        },
        "validator": {
            "path": str(Path(j120_fixture_receipt.__file__).resolve()),
            "sha256": sha256(Path(j120_fixture_receipt.__file__).resolve()),
        },
        "scope": (
            "Static J120/T8011 capability gate for iPad7,1/21H461; source and "
            "fixture evidence only, never a claim of guest boot"
        ),
        "launch_gate": {
            "status": "blocked",
            "reasons": blocked_reasons,
            "springBoardVisible": False,
            "guestTouchRoundTrip": False,
        },
        "inputs": {
            "audit": {
                "path": str(audit_path.resolve()),
                "sha256": audit_sha256,
                "deviceTreeDecodedSha256": audit.get("inputs", {}).get("decoded", {}).get("sha256"),
            },
            "deviceTree": (
                {"path": str(device_tree_path.resolve()), "sha256": sha256(device_tree_path)}
                if device_tree_path else None
            ),
            "qemuSource": {
                "path": str(qemu_source.resolve()),
                "sourcePinClaim": receipt.get("qemuSourcePin", receipt.get("qemuCommit")),
                "sourceHead": receipt_validation.get("derived", {}).get("qemuSourceHead"),
                "sourceWorktreeDirty": receipt_validation.get("derived", {}).get("sourceWorktreeDirty"),
                "sourceDiffSha256": receipt_validation.get("derived", {}).get("sourceDiffSha256"),
            },
            "nativeReceipt": {
                "path": str(receipt_path.resolve()),
                "sha256": sha256(receipt_path),
                "machineList": receipt.get("machineList", []),
                "qomRealized": receipt.get("qomRealized", []),
                "mmioChecked": receipt.get("mmioChecked", []),
                "binding": receipt_validation["binding"],
                "bindingChecks": receipt_checks,
                "derived": receipt_validation.get("derived", {}),
                "profile": fixture_profile,
                "validatedPathsForAudit": sorted(primary_fixture_nodes),
                "combinedValidatedPathsForAudit": sorted(fixture_nodes),
            },
            "dartReceipt": {
                "path": str(dart_receipt_path.resolve()) if dart_receipt_path else None,
                "sha256": sha256(dart_receipt_path) if dart_receipt_path else None,
                "binding": dart_validation.get("binding", "absent"),
                "bindingChecks": dart_validation.get("checks", {}),
                "derived": dart_validation.get("derived", {}),
                "profile": dart_validation.get("receipt", {}).get("artifact") if dart_receipt_path else None,
                "validatedPathsForAudit": sorted(dart_nodes),
            },
        },
        "summary": {
            "nodeCount": len(classified),
            "selectedBootFocusNodeCount": len(selected_paths),
            "untriagedSecondaryNodeCount": sum(
                1 for item in classified if item.get("status") == "untriaged_secondary_node"
            ),
            "statusCounts": dict(sorted(counts.items())),
            "t8011MachinePresent": False,
            "nativeFixtureCompiled": fixture_compiled,
            "nativeFixtureExecuted": fixture_executed,
            "fixtureProfile": fixture_profile,
            "dartFixtureProfile": dart_validation.get("receipt", {}).get("artifact") if dart_receipt_path else None,
        },
        "nodes": classified,
    }


def markdown(manifest: dict[str, Any]) -> str:
    lines = [
        "# J120/T8011 capability gate",
        "",
        f"Launch gate: **{manifest['launch_gate']['status']}**",
        "",
        "This is a static source/fixture report. It does not boot iBoot, XNU, launchd or SpringBoard.",
        "",
        "## Blocking reasons",
        "",
    ]
    lines.extend(f"- {reason}" for reason in manifest["launch_gate"]["reasons"])
    lines.extend(["", "## Node classification", "", "| DT node | Status | Source evidence |", "|---|---|---|"])
    for node in manifest["nodes"]:
        source = ", ".join(node["source_candidates"]) or "—"
        lines.append(f"| `{node['path']}` | `{node['status']}` | {source} |")
    fixture = manifest["inputs"]["nativeReceipt"]
    binding = fixture["binding"]
    derived = fixture.get("derived", {})
    lines.extend([
        "",
        "## Fixture evidence",
        "",
        f"- Receipt provenance: **{binding}**.",
        f"- Profile: `{fixture['profile']}`. Validated paths from this receipt: {len(fixture['validatedPathsForAudit'])}; combined with optional DART evidence: {len(fixture['combinedValidatedPathsForAudit'])}.",
    ])
    if "sourceSnapshotRoot" in derived:
        lines.append(f"- Changed-source snapshot verified: **{fixture['bindingChecks'].get('sourceSnapshotHashes', False)}**.")
    else:
        lines.append(f"- Source worktree dirty: **{derived.get('sourceWorktreeDirty')}**; tracked diff SHA-256: `{derived.get('sourceDiffSha256')}` (untracked files are not covered).")
    lines.extend([
        "- Guest CPU execution: false.",
        "- Apple boot authorization: false.",
        "- SpringBoard visible: false.",
        "- Guest touch round trip: false.",
    ])
    dart = manifest["inputs"].get("dartReceipt", {})
    if dart.get("binding") != "absent":
        lines.insert(-4, f"- DART mapper receipt: **{dart.get('binding')}** (`{dart.get('profile')}`); validated paths: {len(dart.get('validatedPathsForAudit', []))}.")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--qemu-source", type=Path, required=True)
    parser.add_argument("--receipt", type=Path, required=True)
    parser.add_argument("--dart-receipt", type=Path,
                        help="optional bound DART mapper fixture receipt")
    parser.add_argument("--device-tree", type=Path, help="decoded Apple DeviceTree blob; includes all nodes")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--markdown", type=Path)
    args = parser.parse_args()

    manifest = generate(args.audit, args.qemu_source, args.receipt, args.device_tree,
                        args.dart_receipt)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(markdown(manifest), encoding="utf-8")
    print(json.dumps({"output": str(args.output), "status": manifest["launch_gate"]["status"], "summary": manifest["summary"]}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
